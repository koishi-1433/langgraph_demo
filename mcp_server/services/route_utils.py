"""
路线费用估算工具（服务端内部使用）。
"""


def estimate_train_cost(start_location: str, end_location: str, base_rate: float = 0.4) -> float:
    """按两点经纬度的粗略距离估算火车票价（非实时，仅作为降级估算）。"""
    try:
        start_lng, start_lat = map(float, start_location.split(','))
        end_lng, end_lat = map(float, end_location.split(','))
        distance_km = ((end_lng - start_lng) ** 2 + (end_lat - start_lat) ** 2) ** 0.5 * 111
        estimated_cost = max(100, min(800, distance_km * base_rate))
        return estimated_cost
    except Exception:
        return 300.0
