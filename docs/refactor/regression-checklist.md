# Furuya 重构回归清单

> 实验 fork 全面重构期间，每个阶段合并前至少完成下列可执行检查。

## 1. 静态

```bash
# 语法/关键错误（改动路径）
uv run ruff check src/config src/common/database src/platform_io src/chat/message_receive

# 配置拆分冒烟
uv run python -c "from src.config.config import Config; print(len(Config().model_fields))"
```

## 2. 单元/对照（有则跑）

```bash
# A_memorix PageRank 对照（在 A_memorix 仓，需已装 wheel）
python crates/pagerank_rust/tests/test_pagerank_rust_parity.py
```

## 3. 运行时 smoke（手动或脚本）

| 步骤 | 预期 |
|---|---|
| 启动 `python bot.py` / worker | 无 import 错误，配置加载成功 |
| 配置热重载（改 bot_config 触发） | 无异常，WebUI 仍可用 |
| 收一条私聊/群聊 | 入站不丢（背压未触发时） |
| 触发一次回复 | 出站成功 |
| WebUI 打开配置页 | schema/配置可读 |
| 记忆检索（若启用 A_memorix） | search 返回结构正常 |

## 4. 性能观测

- 日志中出现 `慢 SQL 查询` 时记录场景，P1 阶段优先包络
- platform_io 洪峰时 `入站任务达到上限` 计数应有界

## 5. 兼容性

- `from src.config.official_configs import X` 必须继续可用
- `Config` 字段集合不得无故减少（拆分仅搬家）
