"""命令行入口（python main.py）。"""
import asyncio

from app.cli import main

if __name__ == "__main__":
    asyncio.run(main())
