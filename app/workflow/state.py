from dataclasses import dataclass, field
from typing import Literal, Optional, Any, Dict, List
from typing_extensions import TypedDict


class WorkflowState(TypedDict):
    """工作流状态。"""
    user_input: str

    # 意图与置信度
    intent: Literal["chat", "route", "search", "travel"]
    intent_confidence: float

    # 浏览器 GPS 坐标
    gps_coords: Optional[str]

    search_results: Optional[Dict[str, Any]]
    route_results: Optional[str]

    # 数据质量标注
    data_quality: Optional[str]
    is_realtime: Optional[bool]
    warnings: Optional[List[str]]

    final_output: str
    error: Optional[str]

    # 流经的节点顺序
    execution_path: List[str]


# Agent 统一响应格式
@dataclass
class AgentResponse:
    """智能体响应。"""
    success: bool
    content: Any
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
