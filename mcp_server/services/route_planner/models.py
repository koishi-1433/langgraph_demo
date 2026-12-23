"""路线规划结果模型。"""
from typing import Dict, List

from config.formatting import format_duration, format_distance, format_cost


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
        self.actual_mode = ""  # 解析后实际采用的模式（auto 会落为 train / driving）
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
            lines.append("\nTrain Info:")
            train = self.train_info
            lines.extend([
                f"  Train: {train.get('train_number', 'N/A')}",
                f"  Time: {train.get('departure_time', 'N/A')} → {train.get('arrival_time', 'N/A')}",
                f"  Duration: {train.get('duration', 'N/A')}",
                f"  Second class: {train.get('second_class', 'N/A')}"
            ])
        return "\n".join(lines)
