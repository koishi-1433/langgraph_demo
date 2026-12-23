"""
统一高德地图客户端
===================

合并来源：
  - amap_integration.py 的 AMapClient (sync requests)
  - tools/external/map_tools/route_tool.py 的 AmapRouteTool (async aiohttp)

统一为异步 aiohttp 实现，保留双方所有功能。
"""

import logging
import re
import time
import asyncio
from typing import Dict, List, Optional

import aiohttp

from mcp_server.providers.amap.validators import InputValidator
from config.settings import settings

logger = logging.getLogger(__name__)


def _strip_city_suffix(name: str) -> str:
    """去掉城市名末尾的「市」，用于城市名比较与高德 city 参数。"""
    name = (name or "").strip()
    return name[:-1] if name.endswith("市") else name


def _as_text(value) -> str:
    """把高德返回的字段归一为字符串。

    高德对直辖市（北京/上海/天津/重庆）的 addressComponent.city 会返回空列表 []，
    直接 f-string 拼接会得到「[]东城区」（DEF-02）。在 SDK 边界统一归一，
    避免每个调用方各写一份防御。
    """
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return "".join(x for x in value if isinstance(x, str)).strip()
    return ""


class UnifiedAMapClient:
    """统一高德地图客户端（async aiohttp）【带缓存+限速+多Key轮询，不限流】

    整合了 AMapClient 和 AmapRouteTool 的所有功能：
    - 地理编码 / 逆地理编码
    - 驾车 / 公交路线规划
    - IP定位
    - GPS坐标转换
    - POI搜索 / 附近火车站搜索
    - 距离测量
    - 智能地址解析入口
    """

    BASE_URL = "https://restapi.amap.com/v3"
    GEOCODE_URL = "https://restapi.amap.com/v3/geocode/geo"
    REGEO_URL = "https://restapi.amap.com/v3/geocode/regeo"
    CAR_URL = "https://restapi.amap.com/v3/direction/driving"
    TRANSIT_URL = "https://restapi.amap.com/v3/direction/transit/integrated"
    GPS_URL = "https://restapi.amap.com/v3/ip"
    DISTANCE_URL = "https://restapi.amap.com/v3/distance"
    PLACE_TEXT_URL = "https://restapi.amap.com/v3/place/text"
    PLACE_AROUND_URL = "https://restapi.amap.com/v3/place/around"
    COORD_CONVERT_URL = "https://restapi.amap.com/v3/assistant/coordinate/convert"

    # ====================== 核心：多Key轮询 + 全局缓存 + 请求限速 ======================
    AMAP_KEYS = [
        settings.AMAP_API_KEY,
        # 可在这里追加多个高德key，例如：
        # "xxxxxx",
        # "yyyyyy"
    ]
    GEO_CACHE = {}        # 全局地址/坐标缓存
    LAST_API_CALL = 0     # 上一次请求时间戳
    MIN_INTERVAL = 0.4    # 最小请求间隔 0.4秒，压制QPS
    MAX_QPS_RETRIES = 3   # QPS 超限最大重试次数（禁止无限递归）
    key_index = 0         # key轮询下标

    def get_next_key(self):
        """轮询获取下一个高德Key"""
        if not self.AMAP_KEYS:
            return self.api_key
        key = self.AMAP_KEYS[self.key_index]
        self.key_index = (self.key_index + 1) % len(self.AMAP_KEYS)
        return key

    async def rate_limit(self):
        """异步强制请求间隔，防QPS超限"""
        now = time.time()
        wait_sec = self.MIN_INTERVAL - (now - self.LAST_API_CALL)
        if wait_sec > 0:
            await asyncio.sleep(wait_sec)
        self.LAST_API_CALL = time.time()
    # ===================================================================================

    def __init__(self, api_key: Optional[str] = None):
        """
        初始化高德地图客户端

        Args:
            api_key: 高德地图API密钥，默认从 settings 读取
        """
        self.api_key = api_key or settings.AMAP_API_KEY

        # API密钥验证
        if self.api_key and not InputValidator.validate_api_key(self.api_key):
            logger.warning("高德地图API密钥格式异常，部分功能可能不可用")

        self._session: Optional[aiohttp.ClientSession] = None
        logger.info("UnifiedAMapClient 初始化完成（已启用缓存+限速+多Key轮询）")

    async def __aenter__(self):
        """支持 async with UnifiedAMapClient() 自动释放会话（P1-12）"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def _get_session(self) -> aiohttp.ClientSession:
        """获取或创建 aiohttp 会话(异步向高德发送请求)"""
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=15)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self):
        """关闭会话（幂等，可被 lifecycle 重复调用）"""
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _request(self, url: str, params: dict) -> Optional[dict]:
        """通用GET请求 + 限速 + 多Key轮询 + 有上限的 QPS 退避重试（P1-12）"""
        if not self.api_key:
            logger.warning("高德地图API密钥未配置")
            return None

        for attempt in range(self.MAX_QPS_RETRIES):
            # 每次尝试都重新限速并轮询 key，避免递归调用导致堆栈无限增长
            await self.rate_limit()
            params["key"] = self.get_next_key()
            params["output"] = "json"

            try:
                session = await self._get_session()
                async with session.get(url, params=params) as resp:
                    data = await resp.json()

                if data and data.get("info") == "CUQPS_HAS_EXCEEDED_THE_LIMIT":
                    wait_sec = min(2 ** attempt, 8)
                    logger.warning(
                        f"[高德] QPS 超限，第 {attempt + 1}/{self.MAX_QPS_RETRIES} 次重试，"
                        f"等待 {wait_sec}s -> {url}"
                    )
                    await asyncio.sleep(wait_sec)
                    continue

                return data
            except Exception as e:
                logger.error(f"高德API请求异常: {e}")
                return None

        logger.error(f"[高德] QPS 超限重试 {self.MAX_QPS_RETRIES} 次后仍失败 -> {url}")
        return None

    # ==================== 地理编码（带内存缓存） ====================
    async def geocode(self, address: str, city: str = None) -> Optional[str]:
        """地址 → 经纬度坐标。

        注意：这里只负责「调高德地理编码」本身，不做歧义消解与地址真实性校验；
        业务侧请优先使用 resolve_location() / resolve_station()。
        """
        if not address or not str(address).strip():
            return None
        address = str(address).strip()
        cache_key = f"geo_{address}_{city or ''}"
        if cache_key in self.GEO_CACHE:
            return self.GEO_CACHE[cache_key]

        try:
            params = {"address": address}
            # 使用高德原生 city 参数约束城市，避免把城市名拼进 address 导致串城
            if city:
                params["city"] = city
            data = await self._request(self.GEOCODE_URL, params)

            if data and data.get("status") == "1" and data.get("geocodes"):
                location = _as_text(data["geocodes"][0].get("location"))
                if location:
                    self.GEO_CACHE[cache_key] = location
                    return location

            logger.warning(f"地理编码失败: {address}" + (f"（城市: {city}）" if city else ""))
            return None
        except Exception as e:
            logger.error(f"geocode 异常: {e}")
            return None

    # ==================== 地址解析（消歧 / 真实性校验 / 车站定位） ====================

    @staticmethod
    def _is_coord(value: str) -> bool:
        return bool(re.match(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$", str(value or "")))

    @staticmethod
    def _address_tokens(address: str) -> set:
        """从地址中提取用于真实性比对的关键词（去掉泛化词）。"""
        text = str(address or "")
        for word in ("旅游攻略", "游玩攻略", "攻略", "路线", "怎么走", "怎么去",
                     "地址", "位置", "附近", "地方", "这里"):
            text = text.replace(word, " ")
        text = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", " ", text)
        stop = {"不存在", "这个", "那个", "一个", "什么", "未知"}
        tokens = set()
        for chunk in text.split():
            if len(chunk) >= 2 and "不存在" not in chunk:
                tokens.add(chunk)
            # 只按「的」切分，避免把「不存在」切成「不存」误命中其他 POI
            for part in re.split(r"[的]", chunk):
                if len(part) >= 2 and "不存在" not in part:
                    tokens.add(part)
        return {t for t in tokens if t not in stop}

    @classmethod
    def _address_matches(cls, address: str, *texts: str) -> bool:
        """判断解析结果文本里是否真的包含用户输入的关键词（拦截「不存在的地址」被模糊匹配）。"""
        joined = " ".join(str(t) for t in texts if t)
        if not joined:
            return False
        tokens = cls._address_tokens(address)
        if not tokens:
            return False
        return any(token in joined for token in tokens)

    @classmethod
    def _pick_poi(cls, address: str, pois: List[Dict], city_hint: Optional[str] = None) -> Optional[Dict]:
        """从 POI 结果中挑选与输入匹配、且城市一致的首条结果。"""
        tokens = cls._address_tokens(address)
        hint = _strip_city_suffix(city_hint or "")
        for poi in pois or []:
            if not isinstance(poi, dict):
                continue
            loc = _as_text(poi.get("location"))
            if not loc:
                continue
            name = _as_text(poi.get("name"))
            addr = _as_text(poi.get("address"))
            cityname = _strip_city_suffix(_as_text(poi.get("cityname")))
            if hint and cityname and hint not in cityname and cityname not in hint:
                continue
            if tokens and not any(tok in name or tok in addr for tok in tokens):
                continue
            return poi
        return None

    async def resolve_location(self, address: str, city_hint: str = None,
                               kind: str = "auto") -> Optional[str]:
        """把用户输入的地址解析成可靠的经纬度坐标。

        解决三类问题：
        1. 歧义地名（西湖 / 人民广场 / 南京路）被高德解析到外省 —— 结合起点城市做 POI 消歧；
        2. 无效地址（不存在的地址xyz）被模糊匹配到内蒙古 —— 用关键词回验并返回 None；
        3. 坐标字符串（lng,lat）直接透传。
        注意：城市名本身（北京/上海/杭州）允许跨城解析，不会被起点城市带偏。
        """
        if not address or not str(address).strip():
            return None
        address = str(address).strip()
        if self._is_coord(address):
            return re.sub(r"\s+", "", address)
        if kind == "station":
            return await self.resolve_station(address, city_hint=city_hint)

        hint = _strip_city_suffix(city_hint or "")
        plain = await self.geocode(address)
        plain_info = await self.regeocode(plain) if plain else None
        plain_ok = False
        if plain and plain_info:
            formatted = _as_text(plain_info.get("formatted_address"))
            rcity = _strip_city_suffix(_as_text(plain_info.get("city")))
            addr_norm = address[:-1] if address.endswith("市") else address
            # 地址本身就是城市名（如「杭州」「上海」）：允许跨城解析
            is_city_level = bool(rcity) and addr_norm.startswith(rcity[:2]) and len(addr_norm) <= len(rcity) + 1
            consistent = (not hint) or rcity == hint or hint in addr_norm or is_city_level
            plain_ok = self._address_matches(address, formatted) and consistent
            if plain_ok:
                return plain

        if hint:
            # 歧义地名：用起点城市约束做 POI 搜索（高德 geocode 的 city 参数对地标不精准）
            pois = await self.search_poi(address, city=hint)
            best = self._pick_poi(address, pois, city_hint=hint)
            if best:
                return _as_text(best.get("location"))
            alt = await self.geocode(address, city=hint)
            if alt:
                alt_info = await self.regeocode(alt)
                if alt_info and self._address_matches(address, _as_text(alt_info.get("formatted_address"))):
                    return alt
        else:
            pois = await self.search_poi(address)
            best = self._pick_poi(address, pois)
            if best:
                return _as_text(best.get("location"))

        if plain_ok:
            return plain
        logger.warning(f"地址解析未通过校验（可能是无效或歧义地址）: {address}")
        return None

    @staticmethod
    def _pick_station_poi(station_name: str, pois: List[Dict]) -> Optional[Dict]:
        """从 POI 结果里挑选真正的火车站主体，剔除进站口/售票厅/地铁站等附属设施。"""
        junk = ("改签", "售票", "检票", "进站", "出站", "入口", "出口", "通道", "停车场",
                "地铁", "公交", "出租", "服务台", "自助", "候车", "卫生间", "厕所",
                "便利店", "餐厅", "商店", "派出所", "警务", "寄存", "广场", "货运", "站前")
        core = station_name[:-1] if station_name.endswith("站") else station_name
        candidates = []
        for poi in pois or []:
            if not isinstance(poi, dict):
                continue
            name = _as_text(poi.get("name"))
            ptype = _as_text(poi.get("type"))
            loc = _as_text(poi.get("location"))
            if not name or not loc:
                continue
            if "火车站" not in ptype or "货运" in ptype:
                continue
            if any(w in name for w in junk):
                continue
            if station_name not in name and name not in station_name and core not in name:
                continue
            score = 0 if name == station_name else (1 if name.startswith(station_name) else 2)
            candidates.append((score, poi))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    async def resolve_station(self, station_name: str, city_hint: str = None) -> Optional[str]:
        """车站名 → 站体坐标（优先高德 POI 火车站类型，避免 geocode 落到市政府/公交站）。"""
        name = (station_name or "").strip()
        if not name:
            return None
        if not name.endswith("站"):
            name += "站"

        hint = _strip_city_suffix(city_hint or "") or name[:-1][:2]
        for city in ([hint, None] if hint else [None]):
            pois = await self.search_poi(name, city=city, type_="150200")
            best = self._pick_station_poi(name, pois)
            if best:
                return _as_text(best.get("location"))

        # 兜底：geocode 结果仅在文本确实包含该站名时采用
        loc = await self.geocode(name)
        if loc:
            info = await self.regeocode(loc)
            if info and self._address_matches(name, _as_text(info.get("formatted_address"))):
                return loc
        logger.warning(f"车站坐标解析失败: {station_name}")
        return None

    async def regeocode(self, location: str) -> Optional[Dict]:
        """
        逆地理编码：坐标转地址（带缓存）
        """
        cache_key = f"regeo_{location}"
        if cache_key in self.GEO_CACHE:
            return self.GEO_CACHE[cache_key]

        # 🔥 修复：只校验坐标格式，不拦截正常地址
        try:
            # 简单判断是否是经纬度格式：xx.xx,yy.yy
            if "," not in location:
                logger.error(f"regeocode 传入的不是坐标: {location}")
                return None

            # 不再用外部校验器，避免误杀
            lng, lat = location.split(",")
            float(lng.strip())
            float(lat.strip())
        except:
            logger.error(f"坐标格式无效: {location}")
            return None

        params = {"location": location}
        data = await self._request(self.REGEO_URL, params)
        if not data:
            return None

        if data.get("status") == "1":
            regeocode = data.get("regeocode", {})
            address_component = regeocode.get("addressComponent", {})
            # 高德对直辖市返回 city=[]，统一在 SDK 边界归一（DEF-02）
            province = _as_text(address_component.get("province"))
            city = _as_text(address_component.get("city")) or province
            res = {
                "status": "success",
                "location": location,
                "formatted_address": regeocode.get("formatted_address", ""),
                "country": _as_text(address_component.get("country")),
                "province": province,
                "city": city,
                "district": _as_text(address_component.get("district")),
                "township": _as_text(address_component.get("township")),
                "street": _as_text(address_component.get("street")),
                "street_number": _as_text(address_component.get("streetNumber")),
                "business_areas": regeocode.get("businessAreas", []),
            }
            self.GEO_CACHE[cache_key] = res
            return res

        logger.warning(f"逆地理编码失败: {data.get('info', '')}")
        return None
    # ==================== 路线规划 ====================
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

    # ==================== IP定位 ====================
    async def locate_by_ip(self) -> Dict:
        data = await self._request(self.GPS_URL, {})
        if not data:
            return {"status": "error", "error": "IP定位请求失败"}

        if data.get("status") == "1":
            # 高德对直辖市/无数据场景可能返回空列表而不是字符串，统一归一
            province = _as_text(data.get("province"))
            city = _as_text(data.get("city"))
            district = _as_text(data.get("district"))
            location = _as_text(data.get("location"))

            if not city and location:
                regeo = await self.regeocode(location)
                if isinstance(regeo, dict):
                    province = province or _as_text(regeo.get("province"))
                    city = _as_text(regeo.get("city"))
                    district = district or _as_text(regeo.get("district"))

            if not city:
                return {"status": "error", "error": "IP定位未返回有效城市信息"}

            return {
                "status": "success",
                "country": _as_text(data.get("country")),
                "province": province,
                "city": city,
                "district": district,
                "ip": _as_text(data.get("ip")),
                "location": location,
            }

        return {"status": "error", "error": _as_text(data.get("info")) or "IP定位失败"}

    # ==================== 坐标转换 ====================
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

    # ==================== 距离测量 ====================
    async def measure_distance(self, origins: List[str], destination: str) -> Optional[List[Dict]]:
        params = {"origins": "|".join(origins), "destination": destination}
        data = await self._request(self.DISTANCE_URL, params)
        if not data:
            return None

        if data.get("status") == "1":
            return data.get("results", [])
        return None

    # ==================== POI搜索 ====================
    async def search_poi(self, keywords: str, city: Optional[str] = None, type_: Optional[str] = None) -> List[Dict]:
        params = {"keywords": keywords, "extensions": "all"}
        if city:
            params["city"] = city
        if type_:
            # 高德 place/text 的 POI 类型参数名是 types（原实现误写成 type）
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
                city_name = _as_text(addr_info.get("city"))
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

        junk = ("改签", "售票", "检票", "进站", "出站", "入口", "出口", "通道", "停车场",
                "地铁", "公交", "出租", "服务台", "自助", "候车", "卫生间", "厕所",
                "便利店", "餐厅", "商店", "派出所", "警务", "寄存", "广场", "货运", "站前")
        unique = []
        name_set = set()
        for item in all_stations:
            name = _as_text(item.get("name"))
            ptype = _as_text(item.get("type"))
            loc = _as_text(item.get("location"))
            if not name or not loc:
                continue
            # 只保留真正的火车站主体，过滤「北京站改签窗口3」「XX站(西检票厅)」等附属设施
            if "火车站" not in ptype or "货运" in ptype:
                continue
            if any(w in name for w in junk):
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

    # ==================== 便捷入口（原 AmapRouteTool） ====================
    async def get_gps_coordinates(self, address: str, city: str = "") -> Dict:
        """
        获取指定地址的GPS坐标
        """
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
        """
        智能路线规划
        支持：北京到上海 / 到上海（自动用当前IP位置做起点）
        """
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