"""输入校验工具。"""

import re
from typing import Optional, Tuple
from datetime import datetime


class InputValidator:
    """常用输入校验。"""

    @staticmethod
    def validate_coordinate(coord_str: str) -> bool:
        """校验 "经度,纬度" 坐标格式与取值范围。"""
        if not coord_str or not isinstance(coord_str, str):
            return False

        pattern = r'^-?\d+\.?\d*,-?\d+\.?\d*$'
        if not re.match(pattern, coord_str):
            return False

        try:
            lng, lat = map(float, coord_str.split(','))
            return -180 <= lng <= 180 and -90 <= lat <= 90
        except ValueError:
            return False

    @staticmethod
    def validate_date(date_str: str) -> bool:
        """校验 YYYY-MM-DD 日期格式。"""
        if not date_str or not isinstance(date_str, str):
            return False

        try:
            datetime.strptime(date_str, "%Y-%m-%d")
            return True
        except ValueError:
            return False

    @staticmethod
    def validate_address(address: str) -> bool:
        """校验地址非空且长度不超过 200。"""
        if not address or not isinstance(address, str):
            return False

        return len(address.strip()) > 0 and len(address) <= 200

    @staticmethod
    def validate_api_key(api_key: str) -> bool:
        """校验 API 密钥长度（10–100 字符）。"""
        if not api_key or not isinstance(api_key, str):
            return False

        return len(api_key.strip()) >= 10 and len(api_key) <= 100

    @staticmethod
    def sanitize_string(input_str: str, max_length: int = 200) -> str:
        """去除危险字符并截断到指定长度。"""
        if not isinstance(input_str, str):
            return ""

        sanitized = re.sub(r'[<>"\'&]', '', input_str.strip())
        return sanitized[:max_length]

    @staticmethod
    def parse_coordinate(coord_str: str) -> Optional[Tuple[float, float]]:
        """解析坐标字符串为 (经度, 纬度)，非法时返回 None。"""
        if not InputValidator.validate_coordinate(coord_str):
            return None

        try:
            lng, lat = map(float, coord_str.split(','))
            return lng, lat
        except ValueError:
            return None


def validate_required_params(params: dict, required_keys: list) -> Tuple[bool, str]:
    """检查参数字典是否包含全部必填键且值非空。"""
    for key in required_keys:
        if key not in params or params[key] is None:
            return False, f"Missing required parameter: {key}"
        if isinstance(params[key], str) and not params[key].strip():
            return False, f"Empty required parameter: {key}"

    return True, ""
