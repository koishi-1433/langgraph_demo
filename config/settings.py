"""
config/settings.py
配置层：全项目共享的配置管理模块。

所有路径都基于 PROJECT_ROOT（仓库根目录）计算，与当前工作目录无关；
.env 固定从仓库根目录读取。
"""
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# 仓库根目录（config/settings.py 的上两级：config/ → 项目根）
PROJECT_ROOT: Path = Path(__file__).resolve().parents[1]
ENV_FILE: Path = PROJECT_ROOT / ".env"

load_dotenv(ENV_FILE)


class Settings(BaseSettings):
    # ============ LLM 配置（ChatGPT Free / chatanywhere，OpenAI 兼容协议）============
    # 全项目唯一的 LLM 凭据来源：所有 Agent 均经 LLMClientFactory -> LLMClient 使用下面三项
    CHATGPT_FREE_API_KEY: str
    CHATGPT_FREE_BASE_URL: str = "https://api.chatanywhere.tech/v1"
    CHATGPT_FREE_MODEL_NAME: str = "gpt-4o-mini"
    LLM_TIMEOUT: int = 60

    # ============ 高德 / 检索 ============
    AMAP_API_KEY: str

    # TAVILY配置
    TAVILY_API_KEY: str
    TAVILY_MAX_RESULTS: int = 5

    # 日志配置
    LOG_LEVEL: str = 'INFO'
    LOG_FILE: str = str(PROJECT_ROOT / "logs" / "app.log")

    # MCP配置
    BASE_DIR: ClassVar[Path] = PROJECT_ROOT
    MCP_SERVER_SCRIPT: str = str(PROJECT_ROOT / "mcp_server" / "app.py")
    MCP_SERVER_NAME: str = "route_mcp"
    MCP_HTTP_HOST: str = "0.0.0.0"
    MCP_HTTP_PORT: int = 9000
    # 为空 = 同进程直连（默认，全项目统一）；非空 = 走远程 Streamable HTTP
    # MCP 端点（如 http://127.0.0.1:9000/mcp），由 client.py 的
    # create_mcp_client() 统一切换，Agent 不再各自持有 URL。
    MCP_HTTP_URL: str = ""

    # 工作流配置
    MAX_REVIEW_ITERATIONS: int = 3
    REVIEW_PASS_SCORE: int = 75

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding='utf-8',
        extra="ignore"
    )


settings = Settings()
