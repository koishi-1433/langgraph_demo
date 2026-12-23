"""
tests/test_boundaries.py
静态检查分层边界与路径锚定，防止 Agent 与 MCP 服务端再次耦合。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _python_files(package: str):
    return sorted(p for p in (ROOT / package).rglob("*.py") if "__pycache__" not in p.parts)


def test_mcp_server_never_imports_app():
    pattern = re.compile(r"^\s*(?:from|import)\s+app(?:\.|\s|$)", re.M)
    offenders = []
    for path in _python_files("mcp_server"):
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"mcp_server 不应依赖 app 层: {offenders}"


def test_app_only_touches_mcp_server_at_single_client_seam():
    seam = ROOT / "app" / "mcp" / "client.py"
    pattern = re.compile(r"^\s*(?:from|import)\s+mcp_server(?:\.|\s|$)", re.M)
    offenders = []
    for path in _python_files("app"):
        if path == seam:
            continue
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"app 层只允许在 app/mcp/client.py 通过同进程接缝接触 mcp_server: {offenders}"


def test_app_does_not_directly_call_external_providers():
    """Agent / API 不应直接持有高德、12306、Tavily 客户端。"""
    forbidden = ("UnifiedAMapClient", "Py12306Client", "TavilySearch")
    offenders = []
    for path in _python_files("app"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if re.search(rf"^\s*(?:from|import)\s+.*\b{token}\b", text, re.M):
                offenders.append(f"{path.relative_to(ROOT)} -> {token}")
    assert not offenders, f"app 层应通过 MCP 工具访问外部能力: {offenders}"


def test_config_layer_does_not_depend_on_business_packages():
    pattern = re.compile(r"^\s*(?:from|import)\s+(?:app|mcp_server)(?:\.|\s|$)", re.M)
    offenders = []
    for path in _python_files("config"):
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"config 层不应依赖 app/mcp_server: {offenders}"


def test_runtime_paths_are_anchored_to_project_root():
    from config.settings import PROJECT_ROOT, settings

    assert settings.BASE_DIR == PROJECT_ROOT
    assert settings.MCP_SERVER_SCRIPT == str(PROJECT_ROOT / "mcp_server" / "app.py")
    assert settings.LOG_FILE == str(PROJECT_ROOT / "logs" / "app.log")
    assert Path(settings.AMAP_VECTORSTORE_PATH) == PROJECT_ROOT / "data" / "vectorstore"
    assert settings.EMBEDDING_MODEL_DIR == "data/models"
    assert settings.RAG_PERSIST_DIR == "data/rag_db"
