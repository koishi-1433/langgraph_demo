"""路线规划：火车按「市内 → 火车 → 市内」三段展示，总距离取城市间距离。"""
import logging
from datetime import datetime
from typing import Dict, List, Optional
from mcp_server.providers.amap.client import UnifiedAMapClient
from mcp_server.providers.train12306.client import Py12306Client
from mcp_server.services.route_utils import estimate_train_cost
from config.formatting import format_duration, format_distance, format_cost

logger = logging.getLogger(__name__)


class RoutePlanningResult:
    """路线规划结果。"""

    def __init__(self):
        self.transport_mode = ""
        self.total_distance = 0.0  # km
        self.total_duration = 0  # minutes
        self.total_cost = 0.0  # CNY
        self.walking_distance = 0.0  # meters
        self.route_details = []
        self.static_map_url = None
        self.train_info = None
        self.error = None
        self.raw_response = None
        # 数据质量：real / partial / estimated / failed
        self.data_quality = "real"
        self.is_realtime = True
        self.warnings: List[str] = []
        self.segment_1 = {}  # 市内到出发站
        self.segment_2 = {}  # 火车段
        self.segment_3 = {}  # 到达站到目的地

    def to_dict(self) -> Dict:
        return {
            "transport_mode": self.transport_mode,
            "total_distance": round(self.total_distance, 2),
            "total_duration": self.total_duration,
            "total_cost": round(self.total_cost, 2),
            "walking_distance": round(self.walking_distance, 0),
            "route_details": self.route_details,
            "static_map_url": self.static_map_url,
            "train_info": self.train_info,
            "error": self.error,
            "data_quality": self.data_quality,
            "is_realtime": self.is_realtime,
            "warnings": self.warnings,
            "segment_1": self.segment_1,
            "segment_2": self.segment_2,
            "segment_3": self.segment_3,
        }

    def __str__(self) -> str:
        if self.error:
            return f"Route planning failed: {self.error}"
        lines = [
            f"Transport: {self.transport_mode}",
            f"Distance: {format_distance(self.total_distance)}",
            f"Duration: {format_duration(self.total_duration)}",
            f"Cost: {format_cost(self.total_cost)}"
        ]
        if self.walking_distance > 0:
            lines.append(f"Walking: {self.walking_distance:.0f}m")
        if self.static_map_url:
            lines.append(f"Map: {self.static_map_url}")
        if self.train_info:
            lines.append(f"\nTrain Info:")
            train = self.train_info
            lines.extend([
                f"  Train: {train.get('train_number', 'N/A')}",
                f"  Time: {train.get('departure_time', 'N/A')} → {train.get('arrival_time', 'N/A')}",
                f"  Duration: {train.get('duration', 'N/A')}",
                f"  Second class: {train.get('second_class', 'N/A')}"
            ])
        return "\n".join(lines)


class RoutePlanner:
    """路线规划器：驾车 / 公交 / 火车三模式。"""

    def __init__(self, amap_key: str = None, enable_train_info: bool = True, enable_static_map: bool = True):
        self.amap_key = amap_key
        self.enable_train_info = enable_train_info and bool(amap_key)
        self.enable_static_map = enable_static_map and bool(amap_key)

        if amap_key:
            self.amap = UnifiedAMapClient(api_key=amap_key)
        else:
            self.amap = None

        if enable_train_info:
            try:
                self.train_client = Py12306Client(cache_enabled=True, timeout=15)
                logger.info("12306 火车票查询功能已启用")
            except Exception as e:
                logger.warning(f"12306 客户端初始化失败: {e}")
                self.train_client = None
                self.enable_train_info = False
        else:
            self.train_client = None

    async def close(self):
        """释放底层 HTTP 会话（需与创建时处于同一事件循环）。"""
        for name, client in (("amap", self.amap), ("12306", self.train_client)):
            if client and hasattr(client, "close"):
                try:
                    await client.close()
                except Exception as e:
                    logger.debug(f"关闭 {name} 会话时出现异常（已忽略）: {e}")

    async def _city_hint_from_loc(self, location: Optional[str]) -> Optional[str]:
        """坐标 → 所在城市，用于目的地消歧。"""
        if not location:
            return None
        try:
            info = await self.amap.regeocode(location)
            if isinstance(info, dict):
                city = info.get("city") or info.get("province") or ""
                if isinstance(city, (list, tuple)):
                    city = "".join(str(x) for x in city if x)
                city = str(city).strip()
                return city or None
        except Exception as e:
            logger.debug(f"获取城市提示失败: {e}")
        return None

    async def plan_route(self, start: str, end: str, transport_mode: str = "train",
                         user_real_location: str = None) -> "RoutePlanningResult":
        from datetime import datetime
        date = datetime.now().strftime("%Y-%m-%d")

        # 清洗终点名称
        end = self._clean_end_name(end)
        start = self._clean_start_name(start)
        if start in ("当前定位", "我的位置", "当前位置"):
            start = ""

        hint_city = None
        if start:
            start_loc = await self.amap.resolve_location(start)
            hint_city = await self._city_hint_from_loc(start_loc)
        else:
            start_loc = user_real_location
            if not start_loc:
                ip = await self.amap.locate_by_ip()
                if ip.get("status") == "success":
                    start_loc = ip.get("location") or await self.amap.resolve_location(ip.get("city", ""))
                    hint_city = ip.get("city") or None
            if start_loc and not hint_city:
                hint_city = await self._city_hint_from_loc(start_loc)
        end_loc = await self.amap.resolve_location(end, city_hint=hint_city)

        if transport_mode == "train":
            return await self._plan_train_route(start, end, start_loc, end_loc, date, user_real_location)
        elif transport_mode == "driving":
            return await self._plan_driving_route(start, end, start_loc, end_loc)
        elif transport_mode == "transit":
            return await self._plan_transit_route(start, end, start_loc, end_loc, "0")
        else:
            return await self._plan_train_route(start, end, start_loc, end_loc, date, user_real_location)

    def _clean_end_name(self, end: str) -> str:
        """清洗终点名：去掉口语后缀与末尾「站」。"""
        if not end:
            return end
        end = end.strip()
        suffixes = [
            "的旅游规划", "旅游规划", "的旅行规划", "旅行规划",
            "的攻略", "攻略", "的游玩攻略", "游玩攻略",
            "的距离", "距离", "的路线", "路线",
            "怎么走", "怎么去", "怎么坐车", "怎么到达",
            "的高铁", "的火车", "的动车", "的高铁票", "的火车票",
            "附近", "周边", "周围", "好玩吗", "怎么样", "推荐"
        ]
        for suffix in suffixes:
            if end.endswith(suffix):
                end = end[:-len(suffix)].strip()
        # 12306 站名不含「站」
        if end.endswith("站"):
            end = end[:-1].strip()
        return end

    def _clean_start_name(self, start: str) -> str:
        """清洗起点名：去掉前缀、后缀与末尾「站」。"""
        if not start:
            return start
        start = start.strip()
        prefixes = ["从", "在", "去", "往", "到"]
        for prefix in prefixes:
            if start.startswith(prefix):
                start = start[len(prefix):].strip()
        suffixes = ["出发", "起点", "起始地", "出发地"]
        for suffix in suffixes:
            if start.endswith(suffix):
                start = start[:-len(suffix)].strip()
        # 12306 站名不含「站」
        if start.endswith("站"):
            start = start[:-1].strip()
        return start

    def _clean_station_name(self, name: str) -> str:
        """车站名净化：保留「城市 + 站」，去掉附属设施描述。"""
        import re
        if not name:
            return ""
        # 去掉括号内的补充说明
        name = re.sub(r'[（(][^）)]*[）)]', '', str(name))
        name = re.sub(r'[a-zA-Z0-9]', '', name)
        name = re.sub(r'[·•\-\s]+', '', name)
        # 在附属设施关键词处截断
        cut = re.split(r'改签|售票|检票|进站|出站|入口|出口|通道|广场|停车场|自助|候车|地铁|公交|出租|服务台', name)[0]
        cut = cut.strip()
        if not cut:
            return ""
        if len(cut) > 8:
            cut = cut[:8]
        if not cut.endswith("站") and len(cut) >= 2:
            cut = cut + "站"
        return cut

    async def _plan_train_route(self, start: str, end: str, start_loc: str, end_loc: str,
                                date: str, user_real_location: str = None) -> "RoutePlanningResult":
        """规划火车路线：市中心 → 起点站 → 终点站 → 市中心。

        无起点时用定位坐标替代市中心，并选择附近车站。
        """
        result = RoutePlanningResult()
        result.transport_mode = "Train Travel"

        try:
            if not start_loc or not end_loc:
                result.error = "无法解析起点或终点地址，无法规划火车路线"
                result.data_quality = "failed"
                result.is_realtime = False
                return result

            # 1. 起点与坐标
            has_start = bool(start and start.strip() and start != "当前定位")

            if has_start:
                segment1_from = start  # 展示名
                real_start_loc = start_loc  # 城市中心坐标
                logger.info(f"📍 有起点城市: {start}, 城市中心坐标: {real_start_loc}")
            elif user_real_location and user_real_location.strip():
                # 无起点但有 GPS
                segment1_from = "当前定位"
                real_start_loc = user_real_location
                logger.info(f"📍 无起点，使用GPS坐标: {real_start_loc}")
            else:
                segment1_from = "当前定位"
                real_start_loc = start_loc
                logger.info(f"📍 无起点，使用默认坐标: {real_start_loc}")

            # 2. 城市 → 车站映射（使用带「站」的完整站名，便于 POI 解析）
            city_station_map = {
                "北京": "北京南站", "上海": "上海虹桥站",
                "天津": "天津站", "重庆": "重庆北站",
                "广州": "广州南站", "深圳": "深圳北站",
                "杭州": "杭州东站", "南京": "南京南站",
                "武汉": "武汉站", "成都": "成都东站",
                "西安": "西安北站", "济南": "济南西站",
                "长沙": "长沙南站", "郑州": "郑州东站",
                "沈阳": "沈阳北站", "大连": "大连站",
                "青岛": "青岛站", "厦门": "厦门站",
                "苏州": "苏州站", "宁波": "宁波站",
            }

            # 3. 起点站
            start_station_location = None

            if has_start and start in city_station_map:
                # 映射表命中：用映射车站并解析站体坐标
                train_station_from = city_station_map[start]
                start_station_location = await self.amap.resolve_station(train_station_from, city_hint=start)
                logger.info(f"🏙️ 起点城市映射: {start} -> {train_station_from} ({start_station_location})")
            else:
                # 否则搜索附近车站
                start_stations = await self.amap.find_train_stations(real_start_loc, radius=80000)
                if start_stations:
                    nearest_station = start_stations[0]
                    raw_name = nearest_station.get("name", "")
                    train_station_from = self._clean_station_name(raw_name)
                    start_station_location = nearest_station.get("location", real_start_loc)
                    logger.info(f"🚉 附近车站: {raw_name} -> 净化后: {train_station_from} ({start_station_location})")
                else:
                    # 未找到车站则用城市名兜底
                    train_station_from = start if has_start else "未知站点"
                    start_station_location = real_start_loc
                    logger.warning(f"⚠️ 未找到附近车站，使用: {train_station_from}")

            # 4. 终点站
            end_clean = self._clean_end_name(end)

            if end_clean in city_station_map:
                train_station_to = city_station_map[end_clean]
                logger.info(f"🏙️ 终点城市映射: {end_clean} -> {train_station_to}")
            else:
                train_station_to = self._clean_station_name(end_clean)
                logger.info(f"🚉 终点车站: {train_station_to}")

            end_station_loc = await self.amap.resolve_station(train_station_to, city_hint=end_clean)

            # 5. 三段距离与时长

            seg1_dist = 0.0
            seg1_dur = 0.0
            if real_start_loc and start_station_location:
                route1 = await self.amap.driving_route(real_start_loc, start_station_location)
                if route1 and route1.get("status") == "1":
                    path = route1["route"]["paths"][0]
                    seg1_dist = float(path.get("distance", 0)) / 1000
                    seg1_dur = float(path.get("duration", 0)) / 60
                    logger.info(f"🚗 第1段: {seg1_dist:.1f}km, {seg1_dur:.0f}min")

            city_distance = self._calculate_straight_distance(start_loc, end_loc)

            seg3_dist = 15.0
            seg3_dur = 30.0
            if end_station_loc and end_loc:
                route3 = await self.amap.driving_route(end_station_loc, end_loc)
                if route3 and route3.get("status") == "1":
                    path = route3["route"]["paths"][0]
                    seg3_dist = float(path.get("distance", 0)) / 1000
                    seg3_dur = float(path.get("duration", 0)) / 60
                    logger.info(f"🚗 第3段: {seg3_dist:.1f}km, {seg3_dur:.0f}min")

            # 6. 查询 12306 车次
            train_info = await self._get_train_schedule(date, train_station_from, train_station_to)
            train_cost = 0.0
            if train_info and train_info.get("success") and train_info.get("trains"):
                best_train = train_info["trains"][0]
                result.train_info = best_train
                # 车次与余票为实时数据；票价无接口，按距离估算，故标记 partial
                train_cost = estimate_train_cost(start_station_location, end_loc)
                result.data_quality = "partial"
                result.is_realtime = False
                result.warnings.append("车次/余票为 12306 实时数据，票价为按距离估算（12306 余票接口不返回票价）")
                logger.info(f"🚄 查询到 {len(train_info['trains'])} 趟列车")
            else:
                # 查不到车次时不编造，仅保留距离估算并标记 estimated
                result.train_info = None
                result.data_quality = "estimated"
                result.is_realtime = False
                train_cost = estimate_train_cost(start_station_location, end_loc)
                result.warnings.append(
                    "未获取到 12306 实时车次：车次、发车/到达时间、票价均不可用，请以 12306 官方为准"
                )
                result.warnings.append("火车段时长与费用为按距离估算，非实时数据")
                logger.warning("⚠️ 未查询到火车信息，结果标记 estimated（不再填充假车次）")

            # 7. 汇总费用、距离与时长
            train_duration_min = (
                self._parse_train_duration(result.train_info.get("duration", "0"))
                if result.train_info else 0
            )
            if train_duration_min <= 0:
                # 时长无法解析或无实时车次时，按距离估算并标注
                train_duration_min = self._estimate_train_duration(city_distance)
                result.warnings.append(
                    f"火车段按 {city_distance:.0f}km / 高铁约 250km·h⁻¹ 估算约 {train_duration_min} 分钟"
                )

            result.total_cost = train_cost + max(20, seg1_dist * 0.8) + max(20, seg3_dist * 0.8)
            result.total_distance = city_distance
            result.total_duration = int(seg1_dur + train_duration_min + seg3_dur)
            if not result.is_realtime:
                result.warnings.append("总耗时/总费用包含估算成分，仅供出行参考")

            # 8. 组装三段结果

            result.segment_1 = {
                "step": 1,
                "icon": "🚗",
                "mode": "市内交通",
                "from": segment1_from,
                "to": train_station_from,
                "distance": seg1_dist,
                "duration": int(seg1_dur),
                "detail": f"从 {segment1_from} 驾车前往 {train_station_from}，约 {seg1_dist:.1f}km，{int(seg1_dur)}分钟"
            }

            result.segment_2 = {
                "step": 2,
                "icon": "🚄",
                "mode": "高铁",
                "from": train_station_from,
                "to": train_station_to,
                "distance": city_distance,
                "duration": train_duration_min,
                "detail": self._format_train_detail(result.train_info)
            }

            result.segment_3 = {
                "step": 3,
                "icon": "🚗",
                "mode": "市内交通",
                "from": train_station_to,
                "to": end_clean,
                "distance": seg3_dist,
                "duration": int(seg3_dur),
                "detail": f"从 {train_station_to} 驾车前往 {end_clean}市中心，约 {seg3_dist:.1f}km，{int(seg3_dur)}分钟"
            }

            # route_details 文本（车次不可用时不编造，明确写出「暂不可用」）
            if result.train_info:
                train_lines = [
                    f"  车次: {result.train_info.get('train_number', '待查询')}",
                    f"  区间: {result.train_info.get('departure_station', '--')} → {result.train_info.get('arrival_station', '--')}",
                    f"  时间: {result.train_info.get('departure_time', '--:--')} → {result.train_info.get('arrival_time', '--:--')}",
                    f"  历时: {result.train_info.get('duration', '--')}",
                    f"  二等座余票: {result.train_info.get('second_class', '暂无')}",
                    f"  票价: 约 ¥{train_cost:.0f}（按距离估算，非实时）",
                ]
            else:
                train_lines = [
                    "  ⚠️ 实时车次暂不可用（12306 查询失败），以下为估算数据",
                    "  车次: 暂不可用，请查询铁路 12306 官方",
                    "  时间: 暂不可用",
                    f"  历时: {format_duration(train_duration_min)}（按距离估算，非实时）",
                    f"  票价: 约 ¥{train_cost:.0f}（按距离估算，非实时）",
                ]

            result.route_details = [
                f"📍 第1段：市内交通",
                f"  从 {segment1_from} 到 {train_station_from}",
                f"  距离: {seg1_dist:.1f}km",
                f"  用时: {int(seg1_dur)}分钟",
                "",
                f"🚄 第2段：火车",
                f"  从 {train_station_from} → {train_station_to}",
                *train_lines,
                "",
                f"📍 第3段：市内交通",
                f"  从 {train_station_to} 到 {end_clean}市中心",
                f"  距离: {seg3_dist:.1f}km",
                f"  用时: {int(seg3_dur)}分钟",
                "",
                f"📊 总览",
                f"  总距离: {city_distance:.1f}km",
                f"  总耗时: {format_duration(result.total_duration)}",
                f"  总费用: {format_cost(result.total_cost)}",
                f"  数据质量: {result.data_quality}{'（含估算，非实时）' if not result.is_realtime else '（实时）'}",
                *(f"  ⚠️ {w}" for w in result.warnings),
            ]

            logger.info("✅ 火车路线规划完成")
            return result

        except Exception as e:
            result.error = f"规划失败：{str(e)}"
            logger.error(f"_plan_train_route 异常: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return result

    def _parse_train_duration(self, duration_str: str) -> int:
        """火车时长字符串 → 分钟数。"""
        try:
            if not duration_str or duration_str == "--":
                return 0
            if ":" in duration_str:
                parts = duration_str.split(":")
                hours = int(parts[0])
                minutes = int(parts[1])
                return hours * 60 + minutes
            return 0
        except (ValueError, IndexError):
            return 0

    def _format_train_detail(self, train_info: dict) -> str:
        """火车段详情文本（无实时车次时如实说明）。"""
        if not train_info:
            return (
                "⚠️ 实时车次暂不可用（12306 查询失败）\n"
                "车次 / 发车到达时间 / 票价：暂不可用，请查询铁路 12306 官方\n"
                "下方时长与费用为按距离估算，非实时数据"
            )
        return (
            f"车次: {train_info.get('train_number', '待查询')}\n"
            f"区间: {train_info.get('departure_station', '--')} → {train_info.get('arrival_station', '--')}\n"
            f"时间: {train_info.get('departure_time', '--:--')} → {train_info.get('arrival_time', '--:--')}\n"
            f"历时: {train_info.get('duration', '--')}\n"
            f"二等座余票: {train_info.get('second_class', '--')}"
        )

    def _calculate_straight_distance(self, start_loc: str, end_loc: str) -> float:
        try:
            start_lng, start_lat = map(float, start_loc.split(','))
            end_lng, end_lat = map(float, end_loc.split(','))
            import math
            start_lat_rad = math.radians(start_lat)
            start_lng_rad = math.radians(start_lng)
            end_lat_rad = math.radians(end_lat)
            end_lng_rad = math.radians(end_lng)
            delta_lat = end_lat_rad - start_lat_rad
            delta_lng = end_lng_rad - start_lng_rad
            a = (math.sin(delta_lat / 2) ** 2 +
                 math.cos(start_lat_rad) * math.cos(end_lat_rad) * math.sin(delta_lng / 2) ** 2)
            c = 2 * math.asin(math.sqrt(a))
            earth_radius = 6371.0
            distance = earth_radius * c
            return distance
        except Exception as e:
            logger.error(f"直线距离计算失败: {e}")
            return 0.0

    def _should_use_train(self, start_loc: str, end_loc: str) -> bool:
        try:
            distance = self._calculate_straight_distance(start_loc, end_loc)
            return distance > 120.0
        except Exception as e:
            logger.error(f"火车推荐判断失败: {e}")
            return False

    async def _plan_transit_route(self, start: str, end: str, start_loc: str, end_loc: str, strategy: str) -> "RoutePlanningResult":
        result = RoutePlanningResult()
        result.transport_mode = "Public Transit"
        try:
            if not start_loc or not end_loc:
                result.error = "无法解析起点或终点地址，无法规划公交路线"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            # 公交查询须传起点城市，用起点坐标反查得到
            city = ""
            regeo = await self.amap.regeocode(start_loc)
            if isinstance(regeo, dict):
                city = regeo.get("city") or regeo.get("province") or ""
                if isinstance(city, (list, tuple)):
                    city = "".join(str(x) for x in city if x)
                city = str(city).strip()
            if not city:
                city = self._extract_city_from_address(start)
            if not city:
                result.error = "无法确定起点所在城市，无法规划公交路线"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            city_param = city[:-1] if city.endswith("市") else city
            transit_data = await self.amap.transit_route(start_loc, end_loc, city_param, strategy)
            if not transit_data or transit_data.get("status") != "1":
                result.error = f"Transit planning failed: {transit_data.get('info', 'Unknown error')}"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            result.raw_response = transit_data
            route = transit_data.get("route", {})
            transits = route.get("transits", [])
            if not transits:
                straight_km = self._calculate_straight_distance(start_loc, end_loc)
                if straight_km < 1.5:
                    result.error = f"起终点距离较近（约 {straight_km:.1f}km），暂无公交方案，建议步行或驾车"
                else:
                    result.error = "No viable public transit route found"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            best_transit = transits[0]
            if isinstance(best_transit, list):
                best_transit = best_transit[0] if best_transit else {}
            cost_val = best_transit.get("cost", 0)
            if isinstance(cost_val, list):
                cost_val = cost_val[0] if cost_val else 0
            result.total_cost = float(cost_val)
            dur_val = best_transit.get("duration", 0)
            if isinstance(dur_val, list):
                dur_val = dur_val[0] if dur_val else 0
            result.total_duration = int(float(dur_val) / 60)
            dist_val = best_transit.get("distance", 0)
            if isinstance(dist_val, list):
                dist_val = dist_val[0] if dist_val else 0
            result.total_distance = float(dist_val) / 1000
            walk_val = best_transit.get("walking_distance", 0)
            if isinstance(walk_val, list):
                walk_val = walk_val[0] if walk_val else 0
            result.walking_distance = float(walk_val) if walk_val != [] else 0
            result.route_details = self._parse_transit_segments(best_transit.get("segments", []), start, end)
        except Exception as e:
            result.error = f"Public transit route planning failed: {str(e)}"
            result.data_quality = "failed"
            result.is_realtime = False
        return result

    async def _plan_driving_route(self, start: str, end: str, start_loc: str, end_loc: str) -> "RoutePlanningResult":
        result = RoutePlanningResult()
        result.transport_mode = "Driving"
        try:
            if not start_loc or not end_loc:
                result.error = "无法解析起点或终点地址，无法规划驾车路线"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            route_data = await self.amap.driving_route(start_loc, end_loc)
            if not route_data or route_data.get("status") != "1":
                result.error = f"Driving planning failed: {route_data.get('info', 'Unknown error')}"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            route = route_data.get("route", {})
            paths = route.get("paths", [])
            if not paths:
                result.error = "No viable driving route found"
                result.data_quality = "failed"
                result.is_realtime = False
                return result
            best_path = paths[0]
            result.total_distance = float(best_path.get("distance", 0)) / 1000
            result.total_duration = int(float(best_path.get("duration", 0)) / 60)
            # 按里程估算总费用（油费 + 路桥费），标记 partial
            tolls = float(best_path.get("tolls", 0) or 0)
            result.total_cost = round(max(50.0, result.total_distance * 0.8), 2)
            result.data_quality = "partial"
            result.is_realtime = False
            result.warnings.append(
                f"距离/用时为高德实时路线；费用 ¥{result.total_cost:.0f} 为按里程估算（油费+路桥费参考，"
                f"高德路桥费: ¥{tolls:.0f}），非实时"
            )
            result.route_details = [
                f"驾车从 {start} 到 {end}",
                f"  距离: {format_distance(result.total_distance)}",
                f"  用时: {format_duration(result.total_duration)}",
                f"  费用: {format_cost(result.total_cost)}（油费+路桥费估算，非实时）"
            ]
        except Exception as e:
            result.error = f"Driving route planning failed: {str(e)}"
            result.data_quality = "failed"
            result.is_realtime = False
        return result

    async def _plan_train_route_fallback(self, start: str, end: str, date: str) -> "RoutePlanningResult":
        """火车路线兜底：仅用 12306 客户端给出车次。"""
        result = RoutePlanningResult()
        result.transport_mode = "Train Travel (Basic)"
        try:
            if not self.enable_train_info or not self.train_client:
                result.error = "火车票查询功能未启用"
                return result

            query_from = start[:-1] if str(start).endswith("站") else start
            query_to = end[:-1] if str(end).endswith("站") else end
            train_info = await self.train_client.query_train_schedule(
                date=date,
                from_station=query_from,
                to_station=query_to,
                include_price=True
            )

            if train_info and train_info.get("success") and train_info.get("trains"):
                result.train_info = train_info["trains"][0]
                result.route_details = [
                    f"🚄 火车路线: {start} → {end}",
                    f"📅 日期: {date}",
                    f"🔍 共找到 {train_info['total_trains']} 趟列车"
                ]
                if result.train_info:
                    result.route_details.extend([
                        f"✅ 推荐: {result.train_info.get('train_number', 'N/A')}",
                        f"🕐 时间: {result.train_info.get('departure_time', 'N/A')} → {result.train_info.get('arrival_time', 'N/A')}",
                        f"💺 二等座余票: {result.train_info.get('second_class', 'N/A')}"
                    ])
            else:
                error_msg = train_info.get("error", "查询失败") if train_info else "无返回数据"
                result.error = f"火车查询失败: {error_msg}"
        except Exception as e:
            result.error = f"火车路线兜底查询失败: {str(e)}"
            logger.error(f"_plan_train_route_fallback 异常: {e}")
        return result

    async def _get_train_schedule(self, date: str, from_station: str, to_station: str) -> Optional[Dict]:
        """经 12306 客户端查询时刻表与余票。"""
        if not self.enable_train_info or not self.train_client:
            logger.warning("⚠️ 12306 客户端未启用，跳过火车查询")
            return None
        try:
            # 技能接口要求站名不带「站」，查询前统一去掉
            query_from = from_station[:-1] if str(from_station).endswith("站") else from_station
            query_to = to_station[:-1] if str(to_station).endswith("站") else to_station
            result = await self.train_client.query_train_schedule(
                date=date,
                from_station=query_from,
                to_station=query_to,
                include_price=True
            )

            if result.get("success") and result.get("trains"):
                logger.info(f"✅ 查询到 {len(result['trains'])} 趟列车: {from_station} → {to_station}")
                return result
            else:
                error_msg = result.get("error", "未知错误")
                logger.warning(f"⚠️ 火车查询未返回数据: {error_msg}")
                return None

        except Exception as e:
            logger.error(f"❌ 12306 火车票查询失败: {e}")
            return None

    def _estimate_train_duration(self, distance_km: float) -> int:
        """按距离估算火车段耗时：约 250km/h，另加 40 分钟缓冲，下限 60 分钟。"""
        try:
            if distance_km <= 0:
                return 0
            return max(60, int(distance_km / 250.0 * 60 + 40))
        except Exception:
            return 0

    def _extract_city_from_address(self, address: str) -> str:
        cities = ["北京", "上海", "广州", "深圳", "杭州", "南京", "武汉", "成都"]
        for city in cities:
            if city in address:
                return city
        return address[:2] if len(address) >= 2 else address

    def _parse_transit_segments(self, segments: List[Dict], start: str, end: str) -> List[str]:
        """解析高德公交 / 地铁换乘明细。

        每个 segment 可能同时含 walking / bus / railway / taxi，需逐项解析。
        """
        details = [
            f"公共交通：{start} → {end}",
            "换乘明细：",
        ]
        step = 1
        for segment in segments:
            if not isinstance(segment, dict):
                continue

            walking = segment.get("walking")
            if isinstance(walking, list):
                walking = walking[0] if walking else {}
            if isinstance(walking, dict):
                w_dist = float(walking.get("distance") or 0)
                w_dur = int(float(walking.get("duration") or 0) / 60) if walking.get("duration") else 0
                if w_dist > 0:
                    details.append(f"  {step}. 步行约 {w_dist:.0f}m（约 {w_dur} 分钟）")
                    step += 1

            bus = segment.get("bus")
            if isinstance(bus, list):
                bus = bus[0] if bus else {}
            buslines = bus.get("buslines", []) if isinstance(bus, dict) else []
            buslines = [b for b in buslines if isinstance(b, dict)]
            if buslines:
                busline = buslines[0]
                name = busline.get("name") or "公交/地铁"
                dep_stop = busline.get("departure_stop") or {}
                arr_stop = busline.get("arrival_stop") or {}
                dep = dep_stop.get("name", "") if isinstance(dep_stop, dict) else ""
                arr = arr_stop.get("name", "") if isinstance(arr_stop, dict) else ""
                dur = int(float(busline.get("duration") or 0) / 60) if busline.get("duration") else 0
                dist = float(busline.get("distance") or 0)
                seg_text = f"  {step}. 乘坐 {name}"
                if dep or arr:
                    seg_text += f"：{dep} → {arr}"
                seg_text += f"（约 {dur} 分钟 / {dist / 1000:.1f}km）"
                details.append(seg_text)
                step += 1
                for alt in buslines[1:3]:
                    alt_name = alt.get("name")
                    if alt_name:
                        details.append(f"     备选线路：{alt_name}")

            railway = segment.get("railway")
            if isinstance(railway, dict) and railway.get("name"):
                details.append(f"  {step}. 乘坐 {railway.get('name')}")
                step += 1

            taxi = segment.get("taxi")
            if isinstance(taxi, dict) and taxi.get("distance"):
                t_dist = float(taxi.get("distance") or 0)
                t_dur = int(float(taxi.get("duration") or 0) / 60) if taxi.get("duration") else 0
                details.append(f"  {step}. 打车约 {t_dist / 1000:.1f}km（约 {t_dur} 分钟）")
                step += 1

        if step == 1:
            details.append("  （未解析到可用的公交换乘明细）")
        return details

    async def compare_transport_modes(self, start: str, end: str, date: str = None) -> Dict:
        if not date:
            tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            tomorrow = tomorrow.replace(day=tomorrow.day + 1)
            date = tomorrow.strftime("%Y-%m-%d")
        comparisons = {}
        if self.amap:
            try:
                start_loc = await self.amap.resolve_location(start)
                hint_city = await self._city_hint_from_loc(start_loc)
                end_loc = await self.amap.resolve_location(end, city_hint=hint_city)
                if start_loc and end_loc:
                    driving_result = await self._plan_driving_route(start, end, start_loc, end_loc)
                    comparisons["driving"] = driving_result.to_dict()
                    transit_result = await self._plan_transit_route(start, end, start_loc, end_loc, "0")
                    comparisons["transit"] = transit_result.to_dict()
                    if self._should_use_train(start_loc, end_loc):
                        train_result = await self._plan_train_route(start, end, start_loc, end_loc, date)
                        comparisons["train"] = train_result.to_dict()
            except Exception as e:
                return {"error": f"Transport mode comparison failed: {str(e)}"}
        return {
            "start": start,
            "end": end,
            "date": date,
            "comparisons": comparisons
        }

    def get_smart_recommendation(self, start: str, end: str, date: str = None) -> Dict:
        if not date:
            from datetime import datetime
            tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            tomorrow = tomorrow.replace(day=tomorrow.day + 1)
            date = tomorrow.strftime("%Y-%m-%d")
        try:
            city_coordinates = {
                "beijing": "116.397428,39.90923",
                "shanghai": "121.473701,31.230416",
                "guangzhou": "113.264531,23.129110",
                "shenzhen": "114.057868,22.543099",
                "tianjin": "117.200983,39.082367",
                "nanjing": "118.796877,32.060255",
                "hangzhou": "120.155070,30.274084",
                "wuhan": "114.305539,30.593098",
                "chengdu": "104.066541,30.572269",
                "chongqing": "106.551556,29.563009",
                "xian": "108.948024,34.263161",
                "jinan": "117.0036,36.6683",
                "changsha": "112.9836,28.1940"
            }
            start_lower = start.lower()
            end_lower = end.lower()
            city_mapping = {
                "北京": "beijing", "beijing": "beijing",
                "上海": "shanghai", "shanghai": "shanghai",
                "广州": "guangzhou", "guangzhou": "guangzhou",
                "深圳": "shenzhen", "shenzhen": "shenzhen",
                "天津": "tianjin", "tianjin": "tianjin",
                "南京": "nanjing", "nanjing": "nanjing",
                "杭州": "hangzhou", "hangzhou": "hangzhou",
                "武汉": "wuhan", "wuhan": "wuhan",
                "成都": "chengdu", "chengdu": "chengdu",
                "重庆": "chongqing", "chongqing": "chongqing",
                "西安": "xian", "xian": "xian",
                "济南": "jinan", "jinan": "jinan",
                "长沙": "changsha", "changsha": "changsha"
            }
            start_key = city_mapping.get(start_lower)
            end_key = city_mapping.get(end_lower)
            if not start_key or not end_key:
                return {
                    "recommendation": "unknown",
                    "reason": "未知城市，无法提供推荐",
                    "confidence": 0.0
                }
            start_loc = city_coordinates.get(start_key)
            end_loc = city_coordinates.get(end_key)
            if not start_loc or not end_loc:
                return {
                    "recommendation": "unknown",
                    "reason": "城市坐标数据缺失，无法提供推荐",
                    "confidence": 0.0
                }
            straight_distance = self._calculate_straight_distance(start_loc, end_loc)
            if straight_distance > 500:
                return {
                    "recommendation": "train",
                    "reason": f"Long distance (about {straight_distance:.0f}km), train is the most economical and fast choice",
                    "confidence": 0.9,
                    "distance_km": round(straight_distance, 1)
                }
            elif straight_distance > 120:
                return {
                    "recommendation": "train",
                    "reason": f"Medium distance (about {straight_distance:.0f}km), train travel is recommended for distances over 120km",
                    "confidence": 0.8,
                    "distance_km": round(straight_distance, 1)
                }
            elif straight_distance > 50:
                return {
                    "recommendation": "transit",
                    "reason": f"Medium distance (about {straight_distance:.0f}km), public transit is recommended",
                    "confidence": 0.7,
                    "distance_km": round(straight_distance, 1)
                }
            else:
                return {
                    "recommendation": "transit",
                    "reason": f"Short distance (about {straight_distance:.0f}km), public transit is most convenient",
                    "confidence": 0.8,
                    "distance_km": round(straight_distance, 1)
                }
        except Exception as e:
            return {
                "recommendation": "unknown",
                "reason": f"Recommendation analysis failed: {str(e)}",
                "confidence": 0.0
            }