# Maibot Kernel Demo (Rust PoC)

> **状态：PoC 骨架** —— 仅做技术验证（PyO3 通路 + 数值正确性 + 工具链可行性）。**不直接部署到 MaiBot**。

## 目的

为 MaiBot 的 A_memorix 长期记忆子系统探索 Rust 加速路径。Rust 改造的法律落地点是 [A-Dawn/A_memorix](https://github.com/A-Dawn/A_memorix) 的 `MaiBot_branch` 分支（按 `src/A_memorix/MODIFICATION_POLICY.md`），本仓库不直接持有 Rust 业务代码。

本 crate 仅承担：

1. **PyO3 工具链可行性验证** —— Windows / Linux / macOS 三平台编译
2. **数值正确性 baseline** —— 与 A_memorix 的 Python `pagerank.py` 输出对照
3. **集成路径样板** —— 给上游 A_memorix 仓库的 `a_memorix_kernel_rust` crate 提供参考

## 工具链

- Rust 1.97.0 stable
- maturin 1.14+
- pyo3 0.29 (with `extension-module` feature)

工具链通过 `rust-toolchain.toml` 锁定到 `stable-x86_64-pc-windows-gnu`（Windows）。Linux/macOS 上切换：

```bash
rustup target add x86_64-unknown-linux-gnu   # Linux
rustup target add x86_64-apple-darwin         # macOS
```

## 构建

```bash
# 开发构建
cd crates/maibot_kernel_demo
maturin develop --release

# 仅检查编译
cargo check --release
```

## 暴露给 Python 的 API

```python
import maibot_kernel_demo as m

# PageRank：纯 Rust 实现，幂迭代法
scores = m.pagerank(
    adjacency=[[0.0, 1.0, 1.0],
               [1.0, 0.0, 0.0],
               [0.0, 1.0, 0.0]],
    damping=0.85,
    max_iter=100,
    tol=1e-6,
)
# scores == [0.3878..., 0.3418..., 0.2703...] (近似)

# PoC 探针：仅用于验证 PyO3 通路
m.sum_as_string(2, 3)  # "5"
```

## 与 A_memorix `pagerank.py` 的对比计划

1. 在 A_memorix fork 中加 `crates/pagerank_rust/`，把本 crate 的 `pagerank` 实现迁过去
2. A_memorix 上游 `pyproject.toml` 加 `optional-dependencies`：  
   `kernel-rust = ["maibot-kernel-rust>=0.1.0"]`
3. A_memorix `core/retrieval/pagerank.py` 改造为软依赖：  
   ```python
   try:
       from a_memorix_kernel_rust import pagerank as _rust_pagerank
       _HAS_RUST_KERNEL = True
   except ImportError:
       _HAS_RUST_KERNEL = False
   
   def pagerank(...):
       if _HAS_RUST_KERNEL:
           return _rust_pagerank(...)
       # fallback to Python impl
       return _python_pagerank(...)
   ```
4. 通过 subtree 同步回 MaiBot（Furuya 主仓）

## 当前 PoC 限制

- **仅 dense matrix**：未优化稀疏 CSR/CSC（这是 A_memorix 的真实场景）
- **未启用 numpy-binding**：pyo3-ffi 与 numpy 版本需严格对齐，集成时单独处理
- **未做 SIMD/并行化**：单线程基准
- **未做 memory pool**：每次调用重新分配 Vec

## 后续路线（按依赖顺序）

| 阶段 | 目标 | 位置 |
|---|---|---|
| 阶段 0（当前） | PyO3 工具链 + 数值正确性 PoC | 本 crate |
| 阶段 1 | 上游 A_memorix fork + PageRank 迁移 + Python fallback | A-Dawn/A_memorix |
| 阶段 2 | subtree 同步回 MaiBot + 路由开关 | Furuya + 上游 |
| 阶段 3 | 稀疏 CSR/CSC + SIMD | 上游 |
| 阶段 4 | 批量 SQLite upsert / 图邻接批量运算 | 上游 |

## 跨平台注意事项

| 平台 | 工具链 | 备注 |
|---|---|---|
| Windows | `stable-x86_64-pc-windows-gnu` | 需 MinGW-w64 GCC；MSVC 链路更复杂 |
| Linux | `stable-x86_64-unknown-linux-gnu` | glibc 兼容性需考虑 musl alternative |
| macOS | `stable-x86_64-apple-darwin` | universal binary 需额外步骤 |

CI 配置（不在本 PoC 范围）：在 A_memorix 上游仓库加 matrix build workflow。