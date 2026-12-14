# ADR-0002 仅用标准库、tkinter、兼容 Python 3.9

- 状态：Accepted
- 日期：2026-12-14
- 相关：`README.md`、`run.sh`

## Context

需求明确「不要使用额外的包，只用 Python 官方包」。GUI 只能用 `tkinter`（标准库）。

本机实测（macOS 27.2 arm64）：
- `/opt/homebrew/bin/python3` = 3.14.7，`import tkinter` 失败：`No module named '_tkinter'`
- `/opt/homebrew/bin/python3.12` 同样失败
- `/usr/bin/python3` = 3.9.6，`tkinter.TkVersion = 8.5`，可用
- 标准库 `sqlite3/mmap/csv/struct/array/json` 在 3.9 下均可用

因此若代码使用 3.10+ 语法（`match`、运行期 `X | Y`、`dataclass(slots=True)`），
唯一能跑 GUI 的解释器会直接语法错误。

## Options

1. 用 Homebrew Python 3.14 + 要求用户 `brew install python-tk@3.14`：引入系统级安装，
   违背「零额外依赖」的精神，且不同机器行为不一致。
2. 用 3.14 语法，GUI 在本机无法运行：不可接受。
3. **兼容 3.9，使用 `from __future__ import annotations`，避免 3.10+ 运行期特性**：
   在本机系统 Python 可直接跑；Homebrew Python 也能跑测试/CLI。
4. 换 GUI 库（PyQt 等）：违反约束。

## Decision

选 3：
- 最低支持 Python 3.9；CI/测试至少覆盖 3.9 与 3.14。
- 允许 `from __future__ import annotations`，注解可用 `X | None` 的字符串形式，
  但运行期逻辑不得依赖 `|` 类型联合、`match`、`slots=True`、`zoneinfo` 等 3.10+ 特性。
- `run.sh` 依次探测 `python3`、`/usr/bin/python3`、`python3.12`，选择第一个
  `import tkinter` 成功的解释器；都不行时打印安装 `python-tk` 的指引。
- README 明确写出 macOS 的 `_tkinter` 坑。
- 不使用 `sqlite3` 作为索引存储（虽然标准库可用），避免额外文件与并发复杂度；
  用内存列式数组（ADR-0004）。

## Consequences

正面：零 pip 依赖；本机即可运行；代码在旧环境也稳。

代价：不能用新语法糖；类型注解需 `Optional`/`List` 或 future annotations；
Tk 8.5 的控件能力较旧（但 `ttk.Treeview` 足够）。
