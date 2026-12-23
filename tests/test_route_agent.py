"""RouteAgent 的离线单测（使用假 MCPAdapter）。"""
import asyncio

from app.agents.route_agent import RouteAgent


class FakeAdapter:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def call_tool_json(self, name, arguments):
        self.calls.append((name, arguments))
        return self.payload


def test_call_mcp_tool_delegates_to_adapter():
    adapter = FakeAdapter({"ok": True})
    agent = RouteAgent(mcp_adapter=adapter)
    assert asyncio.run(agent._call_mcp_tool("route_planning", {"a": 1})) == {"ok": True}
    assert adapter.calls == [("route_planning", {"a": 1})]


def test_plan_route_driving_success():
    payload = {
        "route_available": True,
        "success": True,
        "actual_mode": "driving",
        "data_quality": "partial",
        "is_realtime": False,
        "warnings": ["估算"],
        "route_info": {
            "transport_mode": "Driving",
            "total_distance": 20.4,
            "total_duration": 35,
            "route_details": ["驾车从 A 到 B"],
        },
    }
    adapter = FakeAdapter(payload)
    agent = RouteAgent(mcp_adapter=adapter)
    res = asyncio.run(agent.plan_route(start="从A", end="B", mode="driving"))
    assert res.success is True
    assert res.content["segments"][0]["from"] == "A"
    assert res.content["actual_mode"] == "driving"
    assert res.content["data_quality"] == "partial"
    assert adapter.calls[0][1] == {"origin": "A", "destination": "B", "mode": "driving"}


def test_plan_route_train_builds_three_segments():
    payload = {
        "route_available": True,
        "success": True,
        "actual_mode": "train",
        "route_info": {
            "transport_mode": "Train Travel",
            "train_info": {
                "train_number": "G1",
                "departure_station": "北京南站",
                "arrival_station": "上海虹桥站",
                "departure_time": "08:00",
                "arrival_time": "12:00",
                "duration": "4h",
                "second_class": "有",
            },
        },
    }
    agent = RouteAgent(mcp_adapter=FakeAdapter(payload))
    res = asyncio.run(agent.plan_route(start="北京", end="上海", mode="auto"))
    segments = res.content["segments"]
    assert len(segments) == 3
    assert segments[1]["detail"].splitlines()[0] == "车次: G1"
    assert segments[2]["to"] == "上海"


def test_plan_route_failure_returns_error():
    agent = RouteAgent(mcp_adapter=FakeAdapter({"route_available": False, "error": "无法解析目的地地址: 火星"}))
    res = asyncio.run(agent.plan_route(start="北京", end="火星"))
    assert res.success is False
    assert "火星" in res.error


def test_plan_route_gps_origin():
    payload = {"route_available": True, "success": True, "actual_mode": "driving", "route_info": {}}
    adapter = FakeAdapter(payload)
    agent = RouteAgent(mcp_adapter=adapter)
    res = asyncio.run(agent.plan_route(start="", end="上海", lat=31.23, lng=121.47))
    assert adapter.calls[0][1]["origin"] == "121.47,31.23"
    assert res.content["origin"] == "121.47,31.23"
