"""
兼容模块：Py12306Client 已统一到 train_crawler.py（基于内置 12306 技能脚本）。
保留此文件仅用于兼容可能存在的旧导入路径，不再包含第二份实现。
"""

from MCP.tool_amap.train_crawler import Py12306Client

__all__ = ["Py12306Client"]
