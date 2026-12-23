"""
config/formatting.py
通用展示格式化工具（时长 / 距离 / 费用），供应用层与服务端共享。
纯字符串格式化，不依赖任何业务模块。
"""


def format_duration(minutes: int) -> str:
    """格式化时长显示；0/负值表示数据缺失，不应伪装成有效结论。"""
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
    """格式化距离显示。"""
    if kilometers < 1:
        return f"{kilometers * 1000:.0f}m"
    return f"{kilometers:.1f}km"


def format_cost(cny: float) -> str:
    """格式化费用显示。"""
    return f"CNY {cny:.2f}"
