"""
12306 火车票查询客户端（基于 12306 技能）
==========================================

车次 / 余票的获取逻辑统一交给随仓库内置的 12306 技能脚本：
    mcp_server/providers/train12306/skill/scripts/query.py --json

本模块只做三件事：
1. 异步子进程调用技能脚本（带超时 / 重试），避免技能内部的 sys.exit 影响主进程；
2. 把退出码、标准错误归一化为项目既有的 {"error": ...} 结构；
3. 将技能输出的字段适配成项目沿用的车次结构
   （train_number / departure_station / departure_time / seats ...）。

说明：12306 余票接口本身不返回票价，因此这里不提供票价字段；
      route_planner 会按距离估算票价并明确标注为非实时。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

from mcp_server.providers.amap.validators import InputValidator

logger = logging.getLogger(__name__)

# 内置 12306 技能（原样拷贝自 WorkBuddy 技能 12306 v1.0.3）
_SKILL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skill")
QUERY_SCRIPT = os.path.join(_SKILL_DIR, "scripts", "query.py")
STATIONS_FILE = os.path.join(_SKILL_DIR, "data", "stations.json")

# 项目旧字段 -> 技能输出字段（按优先级取第一个有值的）
_SEAT_FIELD_MAP = {
    "business_seat": ("swz", "tz"),   # 商务座 / 特等座
    "first_class": ("zy",),           # 一等座
    "second_class": ("ze",),          # 二等座
    "soft_sleeper": ("rw", "dw"),     # 软卧 / 动卧
    "hard_sleeper": ("yw",),          # 硬卧
    "hard_seat": ("yz",),             # 硬座
    "no_seat": ("wz",),               # 无座
}


def _seat_value(raw: Optional[str]) -> str:
    """技能里空值 / '--' 表示该席别无此座别，统一成旧版的「无」。"""
    if raw in (None, "", "--"):
        return "无"
    return str(raw)


def _translate_error(stderr: str, stdout: str, returncode: int) -> str:
    """把技能脚本的 stderr 转成面向调用方的中文错误。"""
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    detail = lines[-1] if lines else ""
    if detail.startswith("Station not found:"):
        return f"找不到车站: {detail.split(':', 1)[1].strip()}"
    if detail.startswith("No data returned"):
        return "12306 未返回车次数据（可能日期超出预售期或暂无车次）"
    if detail.startswith("Non-JSON response"):
        return "12306 返回了非 JSON 响应（可能触发风控或被重定向）"
    if detail.startswith("Invalid time range"):
        return f"查询参数错误: {detail}"
    if detail:
        return f"12306 查询失败: {detail}"
    tail = (stdout or "").strip()[:200]
    return f"12306 查询失败（退出码 {returncode}）{('：' + tail) if tail else ''}"


class Py12306Client:
    """
    12306 火车票查询客户端（技能脚本适配器）

    保留原有异步接口（query_train_schedule / get_station_list / close 等），
    内部改为调用同目录 skill/ 下的 12306 技能脚本。
    """

    def __init__(self, cache_enabled: bool = True, timeout: int = 15):
        """
        初始化客户端

        Args:
            cache_enabled: 保留参数（车站缓存由技能脚本自动维护）
            timeout: 单次查询超时（秒）；技能内部单次 HTTP 请求上限 30s，
                     实际等待会取 max(timeout, 35) 以免过早中断。
        """
        self.cache_enabled = cache_enabled
        self.timeout = timeout
        # 兼容旧调用方（曾用于 aiohttp 会话的手动管理），本实现不持有长连接
        self.session = None
        self._station_codes: Optional[Dict[str, str]] = None

        if not os.path.exists(QUERY_SCRIPT):
            logger.error(f"❌ 12306 技能脚本缺失: {QUERY_SCRIPT}")

    # ---------- 生命周期（兼容旧接口，均为空操作） ----------

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def _init_session(self):
        """旧接口：aiohttp 会话已移除，保留空实现。"""
        return None

    async def close(self):
        """旧接口：不再持有 HTTP 会话，保留空实现。"""
        self.session = None

    # ---------- 子进程调用技能 ----------

    async def _run_skill(self, from_station: str, to_station: str, date: str) -> tuple:
        """调用技能 query.py，返回 (returncode, stdout, stderr)。"""
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        cmd = [
            sys.executable, QUERY_SCRIPT,
            from_station, to_station,
            "--date", date, "--json",
        ]
        wait_seconds = max(float(self.timeout), 35.0)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
        except NotImplementedError:
            # 某些 Windows 事件循环（如 SelectorEventLoop）不支持子进程，
            # 回退到线程中同步执行。
            logger.debug("当前事件循环不支持子进程，回退为线程调用")
            return await asyncio.to_thread(self._run_skill_sync, cmd, wait_seconds)

        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_seconds)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise TimeoutError(f"12306 技能查询超时（>{wait_seconds:.0f}s）")

        return (
            proc.returncode,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    @staticmethod
    def _run_skill_sync(cmd: List[str], wait_seconds: float) -> tuple:
        try:
            cp = subprocess.run(
                cmd, capture_output=True, timeout=wait_seconds,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
            )
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"12306 技能查询超时（>{wait_seconds:.0f}s）")
        return (
            cp.returncode,
            cp.stdout.decode("utf-8", errors="replace"),
            cp.stderr.decode("utf-8", errors="replace"),
        )

    # ---------- 字段适配 ----------

    @staticmethod
    def _adapt_ticket(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """把技能输出的单趟车次（query.py --json）适配成项目沿用的结构。"""
        try:
            seats: Dict[str, str] = {}
            for legacy_key, skill_fields in _SEAT_FIELD_MAP.items():
                value = "无"
                for field in skill_fields:
                    candidate = raw.get(field)
                    if candidate not in (None, "", "--"):
                        value = _seat_value(candidate)
                        break
                seats[legacy_key] = value

            train = {
                "train_number": raw.get("trainCode") or raw.get("trainNo") or "--",
                "departure_station": raw.get("fromStation") or "--",
                "arrival_station": raw.get("toStation") or "--",
                "departure_time": raw.get("departTime") or "--",
                "arrival_time": raw.get("arriveTime") or "--",
                "duration": raw.get("duration") or "--",
                "can_buy": raw.get("canBuy") == "Y",
                "seats": seats,
                "seat_types": list(seats.keys()),
                # 旧 Agent / 工作流读取的顶层快捷字段：值为二等座余票（"有"/数字/"无"）
                "second_class": seats["second_class"],
            }
            return train
        except Exception as e:  # pragma: no cover - 防御性解析
            logger.warning(f"解析车次失败: {e}")
            return None

    # ---------- 核心查询 ----------

    async def query_train_schedule(self, date: str, from_station: str, to_station: str,
                                   include_price: bool = True, max_retries: int = 2) -> Dict:
        """
        查询火车时刻表 / 余票

        Args:
            date: 出发日期 (YYYY-MM-DD)
            from_station: 出发站（支持城市名 / 站名 / 拼音）
            to_station: 到达站
            include_price: 保留参数（12306 余票接口不返回票价）
            max_retries: 最大尝试次数

        Returns:
            {"success": True, "date", "from_station", "to_station", "total_trains", "trains"}
            或 {"error": "..."}
        """
        if not InputValidator.validate_date(date):
            return {"error": f"日期格式错误: {date}"}
        if not InputValidator.validate_address(from_station):
            return {"error": f"出发站格式错误: {from_station}"}
        if not InputValidator.validate_address(to_station):
            return {"error": f"到达站格式错误: {to_station}"}

        if not os.path.exists(QUERY_SCRIPT):
            return {"error": f"12306 技能脚本缺失: {QUERY_SCRIPT}"}

        last_error = "未知错误"
        attempts = max(1, int(max_retries))
        for attempt in range(attempts):
            if attempt > 0:
                await asyncio.sleep(min(1.0 * attempt, 3.0))
            try:
                returncode, stdout, stderr = await self._run_skill(from_station, to_station, date)
            except Exception as e:
                last_error = str(e) if isinstance(e, TimeoutError) else f"查询失败: {e}"
                logger.warning(f"⚠️ 12306 技能调用异常 (尝试 {attempt + 1}/{attempts}): {e}")
                continue

            if returncode != 0:
                last_error = _translate_error(stderr, stdout, returncode)
                # 车站不存在 / 参数错误属于确定性失败，重试无意义
                if last_error.startswith(("找不到车站", "查询参数错误")):
                    logger.warning(f"⚠️ 12306 技能返回错误: {last_error}")
                    return {"error": last_error}
                logger.warning(f"⚠️ 12306 技能返回错误 (尝试 {attempt + 1}/{attempts}): {last_error}")
                continue

            try:
                tickets = json.loads(stdout or "[]")
            except json.JSONDecodeError as e:
                last_error = f"12306 技能输出无法解析: {e}"
                logger.error(f"❌ {last_error}; stdout={stdout[:200]!r}")
                continue

            if not isinstance(tickets, list):
                last_error = "12306 技能返回了意外的数据结构"
                logger.error(f"❌ {last_error}: {type(tickets)}")
                continue

            trains = [t for t in (self._adapt_ticket(r) for r in tickets if isinstance(r, dict)) if t]
            if not trains:
                return {"error": "未找到符合条件的火车班次"}

            trains.sort(key=lambda t: t.get("departure_time") if t.get("departure_time", "--") != "--" else "99:99")

            logger.info(
                f"✅ 12306 技能查询成功: {from_station} → {to_station} "
                f"({date}) 共 {len(trains)} 趟"
            )
            return {
                "success": True,
                "date": date,
                "from_station": from_station,
                "to_station": to_station,
                "total_trains": len(trains),
                "trains": trains,
            }

        return {"error": last_error}

    # ---------- 车站列表（读取技能内置车站数据） ----------

    def _load_station_lookup(self) -> Dict[str, str]:
        if self._station_codes is not None:
            return self._station_codes
        result: Dict[str, str] = {}
        try:
            with open(STATIONS_FILE, "r", encoding="utf-8") as f:
                payload = json.load(f)
            data = payload.get("data", payload)
            name_stations = data.get("NAME_STATIONS") or {}
            for name, info in name_stations.items():
                if isinstance(info, dict) and info.get("station_code"):
                    result[name] = info["station_code"]
        except Exception as e:
            logger.warning(f"加载内置车站数据失败: {e}")
        self._station_codes = result
        return result

    def _get_station_code(self, station_name: str) -> Optional[str]:
        """兼容旧接口：站名 → 电报码（查询时实际由技能脚本负责解析）。"""
        codes = self._load_station_lookup()
        if not station_name:
            return None
        if station_name in codes:
            return codes[station_name]
        trimmed = station_name.strip().rstrip("站")
        if trimmed in codes:
            return codes[trimmed]
        candidates = [(len(n), c) for n, c in codes.items() if n.startswith(trimmed) and len(trimmed) >= 2]
        if candidates:
            candidates.sort()
            return candidates[0][1]
        return None

    async def get_station_list(self) -> Dict[str, str]:
        """获取所有车站（站名 → 电报码）。"""
        return self._load_station_lookup().copy()

    # ---------- 同步包装（兼容旧接口） ----------

    def query_train_schedule_sync(self, date: str, from_station: str, to_station: str,
                                  include_price: bool = True) -> Dict:
        """同步查询火车时刻表（供非异步环境调用）。"""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.query_train_schedule(date, from_station, to_station, include_price))
        try:
            import nest_asyncio
            nest_asyncio.apply()
        except ImportError:
            return {"error": "当前处于事件循环中，请改用 await query_train_schedule(...)"}
        return asyncio.run(self.query_train_schedule(date, from_station, to_station, include_price))

    def get_station_list_sync(self) -> Dict[str, str]:
        """同步获取车站列表。"""
        return self._load_station_lookup().copy()


async def main():
    """测试函数"""
    from datetime import datetime, timedelta

    date = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    async with Py12306Client() as client:
        result = await client.query_train_schedule(
            date=date,
            from_station="北京",
            to_station="上海",
        )

        if result.get("success"):
            print(f"✅ 查询成功！共找到 {result['total_trains']} 趟列车")
            for train in result["trains"][:3]:
                print(f"\n🚄 {train['train_number']}  {train['departure_station']} → {train['arrival_station']}")
                print(f"  时间: {train['departure_time']} → {train['arrival_time']}")
                print(f"  历时: {train['duration']}")
                print(f"  二等座余票: {train['seats']['second_class']}")
        else:
            print(f"❌ 查询失败: {result.get('error')}")


if __name__ == "__main__":
    asyncio.run(main())
