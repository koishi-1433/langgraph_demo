# ticket12306（内置 12306 技能脚本）

本目录是 WorkBuddy 技能 **12306**（v1.0.3）的原样拷贝，用于为本项目的火车票务查询提供数据源：

- `scripts/query.py`：查询 12306 车次时刻与余票，支持 `--json` 结构化输出
- `scripts/stations.py`：解析 / 缓存 12306 车站数据（城市名、站名、拼音 → 电报码）
- `data/stations.json`：技能自带的 7 天车站缓存

调用入口：`mcp_server/providers/train12306/client.py`（`Py12306Client`）。
票务字段映射、超时重试、子进程错误处理都在该适配器中完成，请勿直接修改这里的技能脚本，
以便后续整目录替换为技能新版本。
