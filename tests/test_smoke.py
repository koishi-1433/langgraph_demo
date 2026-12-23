"""联网冒烟测试：真实调用高德 / 12306 / Tavily（需先启动 MCP 服务）。"""
import asyncio

import pytest

from app.mcp.adapter import get_mcp_adapter


def _call(name: str, arguments: dict) -> dict:
    async def go():
        adapter = get_mcp_adapter()
        async with adapter:
            return await adapter.call_tool_json(name, arguments)

    return asyncio.run(go())


def test_reverse_geocode_live(require_mcp):
    regeo = _call("reverse_geocode", {"location": "121.473701,31.230416"})
    assert regeo.get("status") == "success"
    assert "上海" in (regeo.get("city") or "")


def test_route_planning_driving_live(require_mcp):
    res = _call(
        "route_planning",
        {"origin": "上海人民广场", "destination": "上海虹桥火车站", "mode": "driving"},
    )
    info = res.get("route_info") or {}
    assert res.get("route_available") is True
    assert info.get("total_distance", 0) > 0


def test_route_planning_transit_live(require_mcp):
    res = _call(
        "route_planning",
        {"origin": "上海人民广场", "destination": "上海虹桥火车站", "mode": "transit"},
    )
    info = res.get("route_info") or {}
    details = " ".join(info.get("route_details") or [])
    assert res.get("route_available") is True
    assert "地铁" in details


@pytest.mark.xfail(strict=False, reason="12306 当日车次在夜间可能为空")
def test_route_planning_train_live(require_mcp):
    res = _call(
        "route_planning", {"origin": "北京", "destination": "上海", "mode": "train"}
    )
    info = res.get("route_info") or {}
    train_info = info.get("train_info") or {}
    seg1 = info.get("segment_1") or {}
    assert res.get("route_available") is True
    assert bool(train_info.get("train_number"))
    assert float(seg1.get("distance") or 0) > 0


def test_web_search_live(require_mcp):
    res = _call("web_search", {"destination": "上海"})
    assert bool(res.get("success"))
    assert bool(res.get("raw_text"))
