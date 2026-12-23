"""高德客户端的地理编码与地址 / 车站解析能力。"""
import logging
import re
from typing import Dict, Optional

from mcp_server.providers.amap.address import (
    address_matches,
    as_text,
    is_coord,
    pick_poi,
    pick_station_poi,
    strip_city_suffix,
)

logger = logging.getLogger(__name__)


class GeocodingMixin:
    """geocode / regeocode / resolve_location / resolve_station。"""

    async def geocode(self, address: str, city: str = None) -> Optional[str]:
        """地址 → 经纬度；仅调用地理编码，歧义消解与真实性校验见 resolve_location()。"""
        if not address or not str(address).strip():
            return None
        address = str(address).strip()
        cache_key = f"geo_{address}_{city or ''}"
        if cache_key in self.GEO_CACHE:
            return self.GEO_CACHE[cache_key]

        try:
            params = {"address": address}
            # 用 city 参数约束城市，不把城市名拼接进 address
            if city:
                params["city"] = city
            data = await self._request(self.GEOCODE_URL, params)

            if data and data.get("status") == "1" and data.get("geocodes"):
                location = as_text(data["geocodes"][0].get("location"))
                if location:
                    self.GEO_CACHE[cache_key] = location
                    return location

            logger.warning(f"地理编码失败: {address}" + (f"（城市: {city}）" if city else ""))
            return None
        except Exception as e:
            logger.error(f"geocode 异常: {e}")
            return None

    async def resolve_location(self, address: str, city_hint: str = None,
                               kind: str = "auto") -> Optional[str]:
        """把地址解析为可靠的 "lng,lat"。

        - 歧义地名结合起点城市做 POI 消歧；
        - 无效地址用关键词回验，匹配不上返回 None；
        - 坐标字符串原样透传；城市名本身允许跨城解析。
        """
        if not address or not str(address).strip():
            return None
        address = str(address).strip()
        if is_coord(address):
            return re.sub(r"\s+", "", address)
        if kind == "station":
            return await self.resolve_station(address, city_hint=city_hint)

        hint = strip_city_suffix(city_hint or "")
        plain = await self.geocode(address)
        plain_info = await self.regeocode(plain) if plain else None
        plain_ok = False
        if plain and plain_info:
            formatted = as_text(plain_info.get("formatted_address"))
            rcity = strip_city_suffix(as_text(plain_info.get("city")))
            addr_norm = address[:-1] if address.endswith("市") else address
            # 城市名本身（如「杭州」）允许跨城解析
            is_city_level = bool(rcity) and addr_norm.startswith(rcity[:2]) and len(addr_norm) <= len(rcity) + 1
            consistent = (not hint) or rcity == hint or hint in addr_norm or is_city_level
            plain_ok = address_matches(address, formatted) and consistent
            if plain_ok:
                return plain

        if hint:
            # 歧义地名：结合起点城市做 POI 搜索
            pois = await self.search_poi(address, city=hint)
            best = pick_poi(address, pois, city_hint=hint)
            if best:
                return as_text(best.get("location"))
            alt = await self.geocode(address, city=hint)
            if alt:
                alt_info = await self.regeocode(alt)
                if alt_info and address_matches(address, as_text(alt_info.get("formatted_address"))):
                    return alt
        else:
            pois = await self.search_poi(address)
            best = pick_poi(address, pois)
            if best:
                return as_text(best.get("location"))

        if plain_ok:
            return plain
        logger.warning(f"地址解析未通过校验（可能是无效或歧义地址）: {address}")
        return None

    async def resolve_station(self, station_name: str, city_hint: str = None) -> Optional[str]:
        """车站名 → 站体坐标（优先 POI 火车站类型）。"""
        name = (station_name or "").strip()
        if not name:
            return None
        if not name.endswith("站"):
            name += "站"

        hint = strip_city_suffix(city_hint or "") or name[:-1][:2]
        for city in ([hint, None] if hint else [None]):
            pois = await self.search_poi(name, city=city, type_="150200")
            best = pick_station_poi(name, pois)
            if best:
                return as_text(best.get("location"))

        # geocode 兜底：文本须包含站名
        loc = await self.geocode(name)
        if loc:
            info = await self.regeocode(loc)
            if info and address_matches(name, as_text(info.get("formatted_address"))):
                return loc
        logger.warning(f"车站坐标解析失败: {station_name}")
        return None

    async def regeocode(self, location: str) -> Optional[Dict]:
        """逆地理编码：坐标 → 结构化地址（带缓存）。"""
        cache_key = f"regeo_{location}"
        if cache_key in self.GEO_CACHE:
            return self.GEO_CACHE[cache_key]

        try:
            if "," not in location:
                logger.error(f"regeocode 传入的不是坐标: {location}")
                return None

            lng, lat = location.split(",")
            float(lng.strip())
            float(lat.strip())
        except ValueError:
            logger.error(f"坐标格式无效: {location}")
            return None

        params = {"location": location}
        data = await self._request(self.REGEO_URL, params)
        if not data:
            return None

        if data.get("status") == "1":
            regeocode = data.get("regeocode", {})
            address_component = regeocode.get("addressComponent", {})
            # 直辖市 city 可能为空列表，取 province 兜底
            province = as_text(address_component.get("province"))
            city = as_text(address_component.get("city")) or province
            res = {
                "status": "success",
                "location": location,
                "formatted_address": regeocode.get("formatted_address", ""),
                "country": as_text(address_component.get("country")),
                "province": province,
                "city": city,
                "district": as_text(address_component.get("district")),
                "township": as_text(address_component.get("township")),
                "street": as_text(address_component.get("street")),
                "street_number": as_text(address_component.get("streetNumber")),
                "business_areas": regeocode.get("businessAreas", []),
            }
            self.GEO_CACHE[cache_key] = res
            return res

        logger.warning(f"逆地理编码失败: {data.get('info', '')}")
        return None
