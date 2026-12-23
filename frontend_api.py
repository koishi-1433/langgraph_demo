"""
frontend_api.py
兼容入口：保留 `python frontend_api.py` 与 `uvicorn frontend_api:app` 用法。
实际实现在 app/api/app.py。
"""
from app.api.app import app, run

__all__ = ["app"]

if __name__ == "__main__":
    run()
