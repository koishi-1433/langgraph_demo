"""路线几何与费用估算（服务端内部使用）。"""
import math

from config.logging import get_logger

logger = get_logger(__name__)

EARTH_RADIUS_KM = 6371.0
TRAIN_DISTANCE_THRESHOLD_KM = 120.0


def haversine_km(start_loc: str, end_loc: str) -> float:
    """两点（"lng,lat"）间的球面直线距离（公里）；坐标格式错误抛 ValueError。"""
    start_lng, start_lat = map(float, start_loc.split(','))
    end_lng, end_lat = map(float, end_loc.split(','))
    start_lat_rad = math.radians(start_lat)
    end_lat_rad = math.radians(end_lat)
    delta_lat = math.radians(end_lat - start_lat)
    delta_lng = math.radians(end_lng - start_lng)
    a = (math.sin(delta_lat / 2) ** 2 +
         math.cos(start_lat_rad) * math.cos(end_lat_rad) * math.sin(delta_lng / 2) ** 2)
    c = 2 * math.asin(math.sqrt(a))
    return EARTH_RADIUS_KM * c


def straight_distance_km(start_loc: str, end_loc: str) -> float:
    """带异常兜底的直线距离：失败记录日志并返回 0.0。"""
    try:
        return haversine_km(start_loc, end_loc)
    except (ValueError, TypeError, AttributeError) as e:
        logger.error(f"直线距离计算失败: {e}")
        return 0.0


def estimate_train_cost(start_location: str, end_location: str, base_rate: float = 0.4) -> float:
    """按两点直线距离粗略估算火车票价（非实时，仅作为降级估算）。"""
    try:
        distance_km = haversine_km(start_location, end_location)
        return max(100, min(800, distance_km * base_rate))
    except (ValueError, TypeError, AttributeError):
        return 300.0
