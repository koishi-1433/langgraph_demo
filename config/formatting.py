"""时长 / 距离 / 费用的通用展示格式化，纯字符串处理，无业务依赖。"""


def format_duration(minutes: int) -> str:
    """格式化时长；0 或负值视为缺失数据。"""
    if minutes <= 0:
        return "暂无数据"
    if minutes < 60:
        return f"{minutes} minutes"
    hours = minutes // 60
    remaining_minutes = minutes % 60
    if remaining_minutes == 0:
        return f"{hours} hours"
    return f"{hours}h {remaining_minutes}m"


def format_distance(kilometers: float) -> str:
    """格式化距离。"""
    if kilometers < 1:
        return f"{kilometers * 1000:.0f}m"
    return f"{kilometers:.1f}km"


def format_cost(cny: float) -> str:
    """格式化费用。"""
    return f"CNY {cny:.2f}"
