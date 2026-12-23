"""高德客户端的路线、IP 定位、POI 与车站检索能力。"""
import logging
from typing import Dict, List, Optional

from mcp_server.providers.amap.address import TRAIN_STATION_JUNK_WORDS, as_text

logger = logging.getLogger(__name__)


class RoutingMixin:
    """driving / transit / IP 定位 / 坐标转换 / 距离 / POI / 车站 / 便捷入口。"""

    # 路线规划
    async def driving_route(self, origin: str, destination: str) -> Optional[Dict]:
        params = {"origin": origin, "destination": destination}
        return await self._request(self.CAR_URL, params)

    async def transit_route(self, origin: str, destination: str, city: str, strategy: str = "0") -> Optional[Dict]:
        params = {
            "origin": origin,
            "destination": destination,
            "city": city,
            "strategy": strategy,
        }
        return await self._request(self.TRANSIT_URL, params)

    # IP 定位
    async def locate_by_ip(self) -> Dict:
        data = await self._request(self.GPS_URL, {})
        if not data:
            return {"status": "error", "error": "IP定位请求失败"}

        if data.get("status") == "1":
            # 空列表字段统一归一
            province = as_text(data.get("province"))
            city = as_text(data.get("city"))
            district = as_text(data.get("district"))
            location = as_text(data.get("location"))

            if not city and location:
                regeo = await self.regeocode(location)
                if isinstance(regeo, dict):
                    province = province or as_text(regeo.get("province"))
                    city = as_text(regeo.get("city"))
                    district = district or as_text(regeo.get("district"))

            if not city:
                return {"status": "error", "error": "IP定位未返回有效城市信息"}

            return {
                "status": "success",
                "country": as_text(data.get("country")),
                "province": province,
                "city": city,
                "district": district,
                "ip": as_text(data.get("ip")),
                "location": location,
            }

        return {"status": "error", "error": as_text(data.get("info")) or "IP定位失败"}

    # 坐标转换
    async def convert_coords(self, location: str, from_coordsys: str = "gps") -> Dict:
        params = {"locations": location, "coordsys": from_coordsys}
        data = await self._request(self.COORD_CONVERT_URL, params)
        if not data:
            return {"status": "error", "error": "坐标转换请求失败"}

        if data.get("status") == "1":
            return {
                "status": "success",
                "original_location": location,
                "converted_location": data.get("locations", ""),
                "info": data.get("info", ""),
            }

        return {"status": "error", "error": data.get("info", "坐标转换失败")}

    # 距离测量
    async def measure_distance(self, origins: List[str], destination: str) -> Optional[List[Dict]]:
        params = {"origins": "|".join(origins), "destination": destination}
        data = await self._request(self.DISTANCE_URL, params)
        if not data:
            return None

        if data.get("status") == "1":
            return data.get("results", [])
        return None

    # POI 搜索
    async def search_poi(self, keywords: str, city: Optional[str] = None, type_: Optional[str] = None) -> List[Dict]:
        params = {"keywords": keywords, "extensions": "all"}
        if city:
            params["city"] = city
        if type_:
            # 高德 POI 类型参数名为 types
            params["types"] = type_

        data = await self._request(self.PLACE_TEXT_URL, params)
        if data and data.get("status") == "1":
            return data.get("pois", [])
        return []

    async def search_nearby(self, location: str, radius: int = 1000, keywords: Optional[str] = None) -> List[Dict]:
        params = {"location": location, "radius": radius, "extensions": "all"}
        if keywords:
            params["keywords"] = keywords

        data = await self._request(self.PLACE_AROUND_URL, params)
        if data and data.get("status") == "1":
            return data.get("pois", [])
        return []

    async def find_train_stations(self, location: str, radius: int = 15000) -> List[Dict]:
        poi_type = "150200"
        keyword_list = ["火车站", "高铁站", "城际站"]
        all_stations = []

        city_name = ""
        try:
            addr_info = await self.regeocode(location)
            if isinstance(addr_info, dict):
                city_name = as_text(addr_info.get("city"))
        except Exception:
            city_name = ""

        for kw in keyword_list:
            params = {
                "location": location,
                "radius": radius,
                "types": poi_type,
                "keywords": kw,
                "extensions": "all"
            }
            if city_name:
                params["city"] = city_name

            data = await self._request(self.PLACE_AROUND_URL, params)
            if data and data.get("status") == "1":
                all_stations.extend(data.get("pois", []))

        unique = []
        name_set = set()
        for item in all_stations:
            name = as_text(item.get("name"))
            ptype = as_text(item.get("type"))
            loc = as_text(item.get("location"))
            if not name or not loc:
                continue
            # 只保留火车站主体，过滤改签窗口、售票厅等附属设施
            if "火车站" not in ptype or "货运" in ptype:
                continue
            if any(w in name for w in TRAIN_STATION_JUNK_WORDS):
                continue
            if not (name.endswith("站") or ptype.split(";")[-1] == "火车站"):
                continue
            if name in name_set:
                continue
            name_set.add(name)
            unique.append(item)

        try:
            unique.sort(key=lambda x: float(x.get("distance") or 999999))
        except (TypeError, ValueError):
            pass
        return unique

    # 便捷入口
    async def get_gps_coordinates(self, address: str, city: str = "") -> Dict:
        """地址 → GPS 坐标（经纬度与格式化信息）。"""
        location = await self.resolve_location(address, city_hint=city or None)
        if location:
            lng, lat = location.split(",")
            return {
                "status": "success",
                "address": address,
                "city": city,
                "latitude": float(lat),
                "longitude": float(lng),
                "location": location,
            }

        return {"status": "error", "error": "无法获取GPS坐标", "address": address}

    async def smart_route(self, query: str) -> str:
        """自然语言路线规划：支持「北京到上海」「到上海」（起点取当前 IP 位置）。"""
        query = query.strip()

        if "到" not in query:
            return "请输入类似【北京 到 上海】或【到 上海】的格式"

        parts = query.replace(" ", "").split("到")
        if len(parts) != 2:
            return "无法识别起点和终点，请重新输入"

        start_input = parts[0].strip()
        end = parts[1].strip()

        hint_city = None
        if not start_input or start_input in ["当前位置", "这里", "出发地", "起点"]:
            logger.info("[高德工具] 未指定起点，自动IP定位获取当前城市")
            current = await self.locate_by_ip()
            if current.get("status") == "success" and current.get("city"):
                start = current.get("city", "")
                hint_city = start
                logger.info(f"[高德工具] 自动获取起点城市: {start}")
            else:
                return f"无法获取您的当前位置: {current.get('error')}。请直接指定起点，如【北京 到 上海】"
        else:
            start = start_input

        logger.info(f"[高德工具] 开始规划路线: {start} → {end}")
        start_loc = await self.resolve_location(start)
        if not start_loc:
            return f"地址解析失败：{start} → {end}"
        if not hint_city:
            try:
                info = await self.regeocode(start_loc)
                if isinstance(info, dict):
                    hint_city = info.get("city") or info.get("province") or None
            except Exception:
                hint_city = None
        end_loc = await self.resolve_location(end, city_hint=hint_city)

        if not start_loc or not end_loc:
            return f"地址解析失败：{start} → {end}"

        route_data = await self.driving_route(start_loc, end_loc)
        if not route_data:
            return "路线查询失败，请稍后重试"

        paths = route_data.get("route", {}).get("paths", [])
        if not paths:
            return "未查询到可用路线"

        path = paths[0]
        distance_km = int(path["distance"]) / 1000
        duration_min = int(path["duration"]) / 60

        return (
            f"驾车路线：{start} → {end}\n"
            f"全程：{distance_km:.1f} 公里\n"
            f"预计：{duration_min:.0f} 分钟"
        )
