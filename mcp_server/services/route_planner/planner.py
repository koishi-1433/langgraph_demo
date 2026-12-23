"""路线规划器：驾车 / 公交 / 火车三模式。"""
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional

from config.formatting import format_duration, format_distance, format_cost
from mcp_server.providers.amap.client import UnifiedAMapClient
from mcp_server.providers.train12306.client import Py12306Client
from mcp_server.services.route_planner import text as route_text
from mcp_server.services.route_planner.models import RoutePlanningResult
from mcp_server.services.route_planner.train import plan_train_route
from mcp_server.services.route_utils import TRAIN_DISTANCE_THRESHOLD_KM, straight_distance_km

logger = logging.getLogger(__name__)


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

    @staticmethod
    def _failed_result(message: str) -> RoutePlanningResult:
        """构造一个数据质量标记为 failed 的结果。"""
        result = RoutePlanningResult()
        result.error = message
        result.data_quality = "failed"
        result.is_realtime = False
        return result

    async def plan_by_mode(self, origin: str, destination: str, mode: str = "auto") -> RoutePlanningResult:
        """解析起终点并按模式规划；auto 时按直线距离（>120km 选火车）决策。"""
        requested_mode = (mode or "auto").strip().lower()
        origin = (origin or "").strip()
        destination = (destination or "").strip()
        origin_is_current = origin in ("", "当前定位", "我的位置", "当前位置")
        origin_label = "当前定位" if origin_is_current else origin
        hint_city = None

        if origin_is_current:
            # 「当前定位」走 IP 定位，不交给地理编码
            ip_info = await self.amap.locate_by_ip()
            if ip_info.get("status") != "success":
                return self._failed_result(
                    f"无法获取当前定位（IP 定位失败）: {ip_info.get('error', '未知错误')}，请直接指定出发城市"
                )
            hint_city = ip_info.get("city") or None
            start_loc = ip_info.get("location") or None
            if not start_loc and hint_city:
                start_loc = await self.amap.resolve_location(hint_city)
            if not start_loc:
                return self._failed_result("无法获取当前定位坐标，请直接指定出发城市")
            hint_city = hint_city or await self._city_hint_from_loc(start_loc)
        else:
            start_loc = await self.amap.resolve_location(origin)
            if not start_loc:
                return self._failed_result(f"无法解析出发地地址: {origin}")
            hint_city = await self._city_hint_from_loc(start_loc)

        # 用起点城市消解目的地歧义（如 杭州→西湖）
        end_loc = await self.amap.resolve_location(destination, city_hint=hint_city)
        if not end_loc:
            return self._failed_result(f"无法解析目的地地址: {destination}")

        if not self.train_client and self.enable_train_info:
            try:
                self.train_client = Py12306Client(cache_enabled=True, timeout=15)
            except Exception as e:
                logger.warning(f"12306 客户端动态初始化失败: {e}")
                self.enable_train_info = False

        actual_mode = requested_mode
        if requested_mode == "auto":
            distance = self._calculate_straight_distance(start_loc, end_loc)
            if distance > TRAIN_DISTANCE_THRESHOLD_KM:
                actual_mode = "train"
                logger.info(f"距离 {distance:.1f}km > {TRAIN_DISTANCE_THRESHOLD_KM:.0f}km，自动选择火车模式")
            else:
                actual_mode = "driving"
                logger.info(f"距离 {distance:.1f}km <= {TRAIN_DISTANCE_THRESHOLD_KM:.0f}km，自动选择驾车模式")

        if actual_mode == "train":
            result = await self._plan_train_route(
                start="" if origin_is_current else origin,
                end=destination,
                start_loc=start_loc,
                end_loc=end_loc,
                date=datetime.now().strftime("%Y-%m-%d"),
                user_real_location=start_loc if origin_is_current else None,
            )
        elif actual_mode == "transit":
            result = await self._plan_transit_route(origin_label, destination, start_loc, end_loc, "0")
        else:
            actual_mode = "driving"
            result = await self._plan_driving_route(origin_label, destination, start_loc, end_loc)
        result.actual_mode = actual_mode
        return result

    # ── 文本 / 名称处理（委托纯函数，保留实例方法便于测试与扩展）──

    def _clean_end_name(self, end: str) -> str:
        return route_text.clean_end_name(end)

    def _clean_station_name(self, name: str) -> str:
        return route_text.clean_station_name(name)

    def _parse_train_duration(self, duration_str: str) -> int:
        return route_text.parse_train_duration(duration_str)

    def _format_train_detail(self, train_info: dict) -> str:
        return route_text.format_train_detail(train_info)

    def _estimate_train_duration(self, distance_km: float) -> int:
        return route_text.estimate_train_duration(distance_km)

    def _extract_city_from_address(self, address: str) -> str:
        return route_text.extract_city_from_address(address)

    def _parse_transit_segments(self, segments, start: str, end: str):
        return route_text.parse_transit_segments(segments, start, end)

    def _calculate_straight_distance(self, start_loc: str, end_loc: str) -> float:
        """两点（"lng,lat"）间的球面直线距离（公里），失败返回 0.0。"""
        return straight_distance_km(start_loc, end_loc)

    def _should_use_train(self, start_loc: str, end_loc: str) -> bool:
        return self._calculate_straight_distance(start_loc, end_loc) > TRAIN_DISTANCE_THRESHOLD_KM

    async def _plan_train_route(self, start: str, end: str, start_loc: str, end_loc: str,
                                date: str, user_real_location: str = None) -> RoutePlanningResult:
        """火车路线（详见 train.plan_train_route）。"""
        return await plan_train_route(self, start, end, start_loc, end_loc, date, user_real_location)

    async def _plan_transit_route(self, start: str, end: str, start_loc: str, end_loc: str,
                                  strategy: str) -> RoutePlanningResult:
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

    async def _plan_driving_route(self, start: str, end: str, start_loc: str, end_loc: str) -> RoutePlanningResult:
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

    async def _plan_train_route_fallback(self, start: str, end: str, date: str) -> RoutePlanningResult:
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
            error_msg = result.get("error", "未知错误")
            logger.warning(f"⚠️ 火车查询未返回数据: {error_msg}")
            return None
        except Exception as e:
            logger.error(f"❌ 12306 火车票查询失败: {e}")
            return None

    async def compare_transport_modes(self, start: str, end: str, date: str = None) -> Dict:
        if not date:
            tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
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
            tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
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
            if straight_distance > 120:
                return {
                    "recommendation": "train",
                    "reason": f"Medium distance (about {straight_distance:.0f}km), train travel is recommended for distances over 120km",
                    "confidence": 0.8,
                    "distance_km": round(straight_distance, 1)
                }
            if straight_distance > 50:
                return {
                    "recommendation": "transit",
                    "reason": f"Medium distance (about {straight_distance:.0f}km), public transit is recommended",
                    "confidence": 0.7,
                    "distance_km": round(straight_distance, 1)
                }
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
