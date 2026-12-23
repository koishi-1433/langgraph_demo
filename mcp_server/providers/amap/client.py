"""统一高德地图客户端（aiohttp 异步实现）。"""
import asyncio
import logging
import time
from typing import Optional

import aiohttp

from config.settings import settings
from mcp_server.providers.amap.geocoding import GeocodingMixin
from mcp_server.providers.amap.routing import RoutingMixin
from mcp_server.providers.amap.validators import InputValidator

logger = logging.getLogger(__name__)


class UnifiedAMapClient(GeocodingMixin, RoutingMixin):
    """高德地图客户端：支持多 Key 轮询、缓存与限速。

    能力：地理编码 / 逆地理编码、驾车与公交路线、IP 定位、坐标转换、
    POI 搜索、火车站检索、距离测算与地址解析。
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

    # 多 Key 轮询 + 全局缓存 + 请求限速
    AMAP_KEYS = [
        settings.AMAP_API_KEY,
        # 可追加多个 Key，例如：
        # "xxxxxx",
        # "yyyyyy"
    ]
    GEO_CACHE = {}        # 全局地址/坐标缓存
    LAST_API_CALL = 0     # 上一次请求时间戳
    MIN_INTERVAL = 0.4    # 最小请求间隔 0.4秒，压制QPS
    MAX_QPS_RETRIES = 3   # QPS 超限最大重试次数（禁止无限递归）
    key_index = 0         # key轮询下标

    def get_next_key(self):
        """按轮询返回下一个高德 Key。"""
        if not self.AMAP_KEYS:
            return self.api_key
        key = self.AMAP_KEYS[self.key_index]
        self.key_index = (self.key_index + 1) % len(self.AMAP_KEYS)
        return key

    async def rate_limit(self):
        """保证两次请求的最小间隔。"""
        now = time.time()
        wait_sec = self.MIN_INTERVAL - (now - self.LAST_API_CALL)
        if wait_sec > 0:
            await asyncio.sleep(wait_sec)
        self.LAST_API_CALL = time.time()

    def __init__(self, api_key: Optional[str] = None):
        """初始化客户端；api_key 默认取自 settings。"""
        self.api_key = api_key or settings.AMAP_API_KEY

        # 校验 API Key
        if self.api_key and not InputValidator.validate_api_key(self.api_key):
            logger.warning("高德地图API密钥格式异常，部分功能可能不可用")

        self._session: Optional[aiohttp.ClientSession] = None
        logger.info("UnifiedAMapClient 初始化完成（已启用缓存+限速+多Key轮询）")

    async def __aenter__(self):
        """退出 async with 时释放会话。"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def _get_session(self) -> aiohttp.ClientSession:
        """获取或创建 aiohttp 会话。"""
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=15)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self):
        """关闭会话（幂等）。"""
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _request(self, url: str, params: dict) -> Optional[dict]:
        """GET 请求：限速、多 Key 轮询与有上限的 QPS 退避重试。"""
        if not self.api_key:
            logger.warning("高德地图API密钥未配置")
            return None

        for attempt in range(self.MAX_QPS_RETRIES):
            # 每次重试重新限速并轮询 Key，循环而非递归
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
