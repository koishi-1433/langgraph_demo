"""全局配置：路径均以仓库根为基准，与工作目录无关；.env 固定从仓库根读取。"""
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# 仓库根目录
PROJECT_ROOT: Path = Path(__file__).resolve().parents[1]
ENV_FILE: Path = PROJECT_ROOT / ".env"

load_dotenv(ENV_FILE)


class Settings(BaseSettings):
    # LLM（OpenAI 兼容接口，全项目唯一凭据来源）
    CHATGPT_FREE_API_KEY: str
    CHATGPT_FREE_BASE_URL: str = "https://api.chatanywhere.tech/v1"
    CHATGPT_FREE_MODEL_NAME: str = "gpt-4o-mini"
    LLM_TIMEOUT: int = 60

    # 高德地图
    AMAP_API_KEY: str

    # Tavily 搜索
    TAVILY_API_KEY: str
    TAVILY_MAX_RESULTS: int = 5

    # 日志
    LOG_LEVEL: str = 'INFO'
    LOG_FILE: str = str(PROJECT_ROOT / "logs" / "app.log")

    # MCP 服务
    BASE_DIR: ClassVar[Path] = PROJECT_ROOT
    MCP_SERVER_SCRIPT: str = str(PROJECT_ROOT / "mcp_server" / "app.py")
    MCP_SERVER_NAME: str = "route_mcp"
    MCP_HTTP_HOST: str = "0.0.0.0"
    MCP_HTTP_PORT: int = 9000
    # 空 = 同进程直连；非空 = 远程 MCP 端点（如 http://127.0.0.1:9000/mcp）
    MCP_HTTP_URL: str = ""

    # 工作流
    MAX_REVIEW_ITERATIONS: int = 3
    REVIEW_PASS_SCORE: int = 75

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding='utf-8',
        extra="ignore"
    )


settings = Settings()
