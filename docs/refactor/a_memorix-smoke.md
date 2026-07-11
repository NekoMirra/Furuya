# A_memorix 对照 / 冒烟说明

在 `NekoMirra/A_memorix` 仓库（`feat/rust-pagerank-poc`）中：

## PageRank 对照

```bash
# 需已 maturin build 并装入 .venv
.venv/Scripts/python.exe crates/pagerank_rust/tests/test_pagerank_rust_parity.py
.venv/Scripts/python.exe crates/pagerank_rust/tests/test_graph_store_pagerank_rust.py
```

期望：`ALL PASSED` / `PASS`。

## 结构编译

```bash
.venv/Scripts/python.exe -c "import py_compile; from pathlib import Path
[py_compile.compile(str(p), doraise=True) for p in Path('core/runtime').glob('kernel_*.py')]
py_compile.compile('core/runtime/sdk_memory_kernel.py', doraise=True)
[py_compile.compile(str(p), doraise=True) for p in Path('core/storage/metadata').glob('*.py')]
print('OK')"
```

## Furuya 侧 smoke

```bash
uv run python scripts/refactor_smoke.py
uv run pytest pytests/test_llm_response_cache.py -q
```
