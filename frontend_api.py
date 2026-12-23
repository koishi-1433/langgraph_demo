"""Web 服务入口（python frontend_api.py / uvicorn frontend_api:app）。"""
from app.api.app import app, run

__all__ = ["app"]

if __name__ == "__main__":
    run()
