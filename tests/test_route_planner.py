"""RoutePlanner 模式决策与纯函数的离线单测（假高德客户端）。"""
import asyncio

from mcp_server.services.route_planner import RoutePlanner, RoutePlanningResult

BEIJING = "116.397428,39.90923"
SHANGHAI = "121.473701,31.230416"
SUZHOU = "120.585316,31.298886"


class FakeAmap:
    def __init__(self, locations, ip_result=None):
        self.locations = locations
        self.ip_result = ip_result or {
            "status": "success",
            "location": SHANGHAI,
            "city": "上海",
        }

    async def resolve_location(self, name, city_hint=None):
        return self.locations.get(name)

    async def locate_by_ip(self):
        return self.ip_result

    async def regeocode(self, location):
        return {"city": "上海"}


def _planner(amap):
    planner = object.__new__(RoutePlanner)
    planner.amap = amap
    planner.amap_key = "test-key"
    planner.enable_train_info = False
    planner.enable_static_map = False
    planner.train_client = None
    return planner


def test_auto_chooses_train_for_long_distance():
    amap = FakeAmap({"北京": BEIJING, "上海": SHANGHAI})
    planner = _planner(amap)
    captured = {}

    async def fake_train(**kwargs):
        captured.update(kwargs)
        result = RoutePlanningResult()
        result.transport_mode = "Train Travel"
        return result

    planner._plan_train_route = fake_train
    res = asyncio.run(planner.plan_by_mode("北京", "上海", "auto"))
    assert res.actual_mode == "train"
    assert captured["start"] == "北京"
    assert captured["end"] == "上海"


def test_auto_chooses_driving_for_short_distance():
    amap = FakeAmap({"上海": SHANGHAI, "苏州": SUZHOU})
    planner = _planner(amap)
    captured = {}

    async def fake_driving(start, end, start_loc, end_loc):
        captured.update(start=start, end=end)
        return RoutePlanningResult()

    planner._plan_driving_route = fake_driving
    res = asyncio.run(planner.plan_by_mode("上海", "苏州", "auto"))
    assert res.actual_mode == "driving"
    assert captured == {"start": "上海", "end": "苏州"}


def test_transit_dispatch_passes_strategy():
    amap = FakeAmap({"上海": SHANGHAI, "苏州": SUZHOU})
    planner = _planner(amap)
    captured = {}

    async def fake_transit(start, end, start_loc, end_loc, strategy):
        captured.update(strategy=strategy)
        return RoutePlanningResult()

    planner._plan_transit_route = fake_transit
    res = asyncio.run(planner.plan_by_mode("上海", "苏州", "transit"))
    assert res.actual_mode == "transit"
    assert captured["strategy"] == "0"


def test_empty_origin_uses_ip_location():
    amap = FakeAmap({"苏州": SUZHOU})
    planner = _planner(amap)
    captured = {}

    async def fake_driving(start, end, start_loc, end_loc):
        captured.update(start=start, end=end, start_loc=start_loc, end_loc=end_loc)
        return RoutePlanningResult()

    planner._plan_driving_route = fake_driving
    res = asyncio.run(planner.plan_by_mode("当前定位", "苏州", "driving"))
    assert res.actual_mode == "driving"
    assert captured["start"] == "当前定位"
    assert captured["start_loc"] == SHANGHAI
    assert captured["end_loc"] == SUZHOU


def test_unresolved_destination_returns_failed_result():
    planner = _planner(FakeAmap({"北京": BEIJING}))
    res = asyncio.run(planner.plan_by_mode("北京", "火星", "driving"))
    assert "目的地" in res.error
    assert res.data_quality == "failed"
    assert res.is_realtime is False


def test_ip_failure_returns_failed_result():
    amap = FakeAmap({}, ip_result={"status": "error", "error": "ip blocked"})
    planner = _planner(amap)
    res = asyncio.run(planner.plan_by_mode("", "上海", "auto"))
    assert "IP 定位失败" in res.error
    assert res.data_quality == "failed"


def test_parse_train_duration_and_clean_station_name():
    planner = _planner(None)
    assert planner._parse_train_duration("1:30") == 90
    assert planner._parse_train_duration("--") == 0
    assert planner._parse_train_duration("1:x") == 0
    assert planner._clean_station_name("北京南站(北广场)") == "北京南站"
    assert planner._clean_station_name("北京南站售票处") == "北京南站"
