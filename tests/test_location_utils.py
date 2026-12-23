"""起终点解析公共工具的离线单测。"""
import asyncio

from app.agents.location_utils import (
    looks_like_place,
    parse_gps_coords,
    parse_origin_destination,
    resolve_gps_area,
    strip_place_prefix,
)


class FakeAdapter:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def call_tool_json(self, name, arguments):
        self.calls.append((name, arguments))
        return self.payload


def test_strip_place_prefix():
    assert strip_place_prefix(" 从北京 ") == "北京"
    assert strip_place_prefix("上海") == "上海"
    assert strip_place_prefix(None) == ""


def test_parse_origin_destination_variants():
    assert parse_origin_destination("从北京到上海怎么走") == ("北京", "上海")
    assert parse_origin_destination("到上海的路线") == ("", "上海")
    assert parse_origin_destination("西安有什么好玩的") == ("", "西安有什么好玩的")


def test_looks_like_place_filters():
    assert looks_like_place("上海")
    assert not looks_like_place("上海有什么好玩的")
    assert not looks_like_place("南京路便利店")
    assert not looks_like_place("西")
    assert not looks_like_place("")


def test_parse_gps_coords():
    assert parse_gps_coords("31.23,121.47") == (31.23, 121.47)
    assert parse_gps_coords("bad") is None
    assert parse_gps_coords("") is None
    assert parse_gps_coords(None) is None
    assert parse_gps_coords("1,2,3") is None


def test_resolve_gps_area_success():
    adapter = FakeAdapter({"status": "success", "city": "上海市", "district": "黄浦区"})
    assert asyncio.run(resolve_gps_area(adapter, "31.23,121.47")) == ("上海市", "黄浦区")
    assert adapter.calls == [("reverse_geocode", {"location": "121.47,31.23"})]


def test_resolve_gps_area_failures():
    assert asyncio.run(resolve_gps_area(FakeAdapter({"status": "error"}), "31.23,121.47")) == ("", "")
    assert asyncio.run(resolve_gps_area(FakeAdapter({}), "bad")) == ("", "")
