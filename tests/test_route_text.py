"""路线规划纯文本工具的离线单测。"""
from mcp_server.services.route_planner import text as rt


def test_clean_end_name_strips_suffix_and_station():
    assert rt.clean_end_name("上海站") == "上海"
    assert rt.clean_end_name("上海怎么走") == "上海"
    assert rt.clean_end_name("北京的攻略") == "北京"
    assert rt.clean_end_name("") == ""


def test_clean_station_name_keeps_main_station():
    assert rt.clean_station_name("北京南站(北广场)") == "北京南站"
    assert rt.clean_station_name("北京南站售票处") == "北京南站"
    assert rt.clean_station_name("北京南") == "北京南站"
    assert rt.clean_station_name("") == ""


def test_parse_train_duration():
    assert rt.parse_train_duration("2:05") == 125
    assert rt.parse_train_duration("--") == 0
    assert rt.parse_train_duration("1:x") == 0
    assert rt.parse_train_duration("") == 0


def test_format_train_detail_and_build_lines():
    train = {
        "train_number": "G1",
        "departure_station": "北京南",
        "arrival_station": "上海虹桥",
        "departure_time": "09:00",
        "arrival_time": "13:28",
        "duration": "4:28",
        "second_class": "有票",
    }
    detail = rt.format_train_detail(train)
    assert "G1" in detail and "北京南" in detail and "有票" in detail
    lines = rt.build_train_lines(train, 268, 350)
    assert any("车次: G1" in line for line in lines)
    assert any("约 ¥350" in line for line in lines)

    fallback_detail = rt.format_train_detail(None)
    assert "暂不可用" in fallback_detail
    fallback_lines = rt.build_train_lines(None, 268, 300)
    assert any("暂不可用" in line for line in fallback_lines)


def test_estimate_duration_and_extract_city():
    assert rt.estimate_train_duration(0) == 0
    assert rt.estimate_train_duration(250) == 100
    assert rt.estimate_train_duration(100) == 64
    assert rt.extract_city_from_address("杭州市西湖区") == "杭州"
    assert rt.extract_city_from_address("某地") == "某地"


def test_parse_transit_segments_all_kinds():
    segments = [{
        "walking": {"distance": "200", "duration": "180"},
        "bus": {"buslines": [
            {
                "name": "地铁1号线",
                "departure_stop": {"name": "人民广场"},
                "arrival_stop": {"name": "虹桥"},
                "duration": "900",
                "distance": "12000",
            },
            {"name": "备选线"},
        ]},
        "railway": {"name": "G123"},
        "taxi": {"distance": "3000", "duration": "600"},
    }]
    lines = rt.parse_transit_segments(segments, "人民广场", "虹桥")
    joined = "\n".join(lines)
    assert "步行约 200m（约 3 分钟）" in joined
    assert "乘坐 地铁1号线：人民广场 → 虹桥（约 15 分钟 / 12.0km）" in joined
    assert "备选线路：备选线" in joined
    assert "乘坐 G123" in joined
    assert "打车约 3.0km（约 10 分钟）" in joined

    empty = rt.parse_transit_segments([], "A", "B")
    assert "未解析到可用的公交换乘明细" in "\n".join(empty)
