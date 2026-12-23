"""
tests/smoke_check.py
联网冒烟测试（人工运行）：经 MCPAdapter 调用真实工具，覆盖高德路线、12306、定位、搜索与 RAG 状态。

用法（项目根目录）：
    python tests/smoke_check.py
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.mcp.adapter import get_mcp_adapter  # noqa: E402


async def main() -> int:
    failures = []
    total = 0

    def check(name: str, ok: bool, detail: str = ""):
        nonlocal total
        total += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    adapter = get_mcp_adapter()
    async with adapter:
        tools = [t.name for t in await adapter.session.list_tools()]
        check("tool list", "reverse_geocode" in tools and len(tools) == 9, ", ".join(tools))

        regeo = await adapter.call_tool_json(
            "reverse_geocode", {"location": "121.473701,31.230416"}
        )
        check(
            "reverse_geocode",
            regeo.get("status") == "success" and "上海" in (regeo.get("city") or ""),
            f"{regeo.get('city')}{regeo.get('district')}",
        )

        driving = await adapter.call_tool_json(
            "route_planning",
            {"origin": "上海人民广场", "destination": "上海虹桥火车站", "mode": "driving"},
        )
        check(
            "route_planning driving",
            driving.get("route_available") is True
            and driving.get("route_info", {}).get("total_distance", 0) > 0,
            f"quality={driving.get('data_quality')}, "
            f"{driving.get('route_info', {}).get('total_distance')}km, "
            f"{driving.get('route_info', {}).get('total_duration')}min",
        )

        transit = await adapter.call_tool_json(
            "route_planning",
            {"origin": "上海人民广场", "destination": "上海虹桥火车站", "mode": "transit"},
        )
        details = " ".join(transit.get("route_info", {}).get("route_details") or [])
        check(
            "route_planning transit",
            transit.get("route_available") is True and "地铁" in details,
            f"quality={transit.get('data_quality')}, "
            f"{transit.get('route_info', {}).get('total_distance')}km, "
            f"{transit.get('route_info', {}).get('total_duration')}min",
        )

        train = await adapter.call_tool_json(
            "route_planning", {"origin": "北京", "destination": "上海", "mode": "train"}
        )
        train_info = train.get("route_info", {}).get("train_info") or {}
        seg1 = train.get("route_info", {}).get("segment_1") or {}
        check(
            "route_planning train + 12306",
            train.get("route_available") is True
            and bool(train_info.get("train_number"))
            and float(seg1.get("distance") or 0) > 0,
            f"train={train_info.get('train_number')}, seg1={seg1.get('distance')}km",
        )

        bad_mode = await adapter.call_tool_json(
            "route_planning", {"origin": "上海", "destination": "杭州", "mode": "fly"}
        )
        check("invalid mode", bad_mode.get("route_available") is False, bad_mode.get("error", ""))

        search = await adapter.call_tool_json("web_search", {"destination": "上海"})
        check(
            "web_search",
            bool(search.get("success")) and bool(search.get("raw_text")),
            f"queries={search.get('query_count')}, raw_len={len(search.get('raw_text') or '')}",
        )

        rag = await adapter.call_tool_json("rag_stats", {})
        check(
            "rag_stats",
            "enabled" in rag and "persist_directory" in rag,
            f"enabled={rag.get('enabled')}, dir={rag.get('persist_directory')}, init_error={rag.get('error')}",
        )

    print("=" * 60)
    print(json.dumps({"passed": total - len(failures), "total": total, "failed": failures}, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
