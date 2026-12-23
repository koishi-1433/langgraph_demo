"""
main.py
兼容入口：保留原有的 `python main.py` 启动方式。
实际实现在 app/cli.py。
"""
import asyncio

from app.cli import main

if __name__ == "__main__":
    asyncio.run(main())
