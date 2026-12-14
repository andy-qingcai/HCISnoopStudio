# ADR-0011 Agent 友好 CLI、JSON 契约与打包分发

- 状态：Accepted
- 日期：2026-12-15
- 相关：[cli-and-packaging.md](../../05-detailed-design/cli-and-packaging.md)、`presentation/cli.py`

## Context

团队里既有 GUI 用户，也有脚本/AI agent。需求：
- 命令行快速过滤/导出，输出可被程序稳定解析；
- 大文件/目录/zip 都走同一路径；
- 零第三方 Python 依赖，团队成员解压即用，同时保留 `python -m` 与 pip 安装方式。

## Decision

### CLI 契约

- 命令：`gui/info/scan/query/export/btsnooz/selftest`；无参数或有位置参数时兼容旧行为
  （打开 GUI）。`python -m hci_analyzer` 与打包后的 `hci-studio` 等价。
- 共享过滤：`--query/-q` mini-language；`--from/--to` 时间边界（包含/不包含，半开区间）；
  `--no-dedupe`；`--progress auto|never`；`--quiet`。
- `query` 分页：`--offset`（优先）或 `--page/--page-size`；`--limit`/`--page-size`；
  返回 `matched/offset/limit/returned/has_more/next_offset`，不再静默夹紧越界页。
- `export`：`--out`、`--columns`、`--all`、`--bom`、`--from/--to`、`--json` 报告、
  `--fail-empty`。
- 退出码：0 成功（含 0 命中）；2 参数/格式/IO/查询错误；3 `--fail-empty` 且为空；1 未预期异常。
- stdout 只放数据/JSON/CSV；进度只写 stderr 且仅在 TTY 且非 JSON/quiet 时输出。
- 校验顺序：先解析查询/时间/列，再打开日志（避免坏查询先索引 1 GB）。
- JSON（`--json`）：
  - 顶层包含 `schema_version:"1.0"`、`ok`、`command`、`tool{name,version}`；
    `info/query/export/scan` 在保持旧字段（`path/records/matched/rows/...`）的同时加入信封字段。
  - 失败时也向 stdout 输出 `{schema_version, ok:false, command, errors:[{code,message}]}`，
    stderr 保留可读错误。
  - `query` 行字段类型化：`handle/att_handle/status` 为 int 或 null，附 `*_text` 兼容字段；
    `time_unix_ns`、`time_rel_ms`、`file`（来源文件）、`gatt_uuid` 列表、`att_opcode`、
    `truncated`、`subtype`。
  - 数值/时间：绝对时间输入 naive ISO 按 **UTC** 解释（避免不同机器 TZ 结果不同）；显式
    时区用 `Z` 或 `+08:00`；相对时间用 `Decimal` 精确到 ns。

### 打包

- 规范版本号来源：`hci_analyzer.__version__`（pyproject 同步）。
- `tools/build_dist.py` 用标准库 `zipapp` 生成：
  - `dist/hci_snoop_studio.pyz`（压缩，含全部运行代码）；
  - `dist/hci-studio` POSIX 启动器：CLI 只需 Python≥3.9，GUI 才检查 tkinter；
  - `dist/HCI Snoop Studio.command`（macOS 双击）；
  - `dist/install.sh`（复制到 `~/.local/share/hci-snoop-studio` 并链接 `~/.local/bin/hci-studio`）；
  - `dist/hci-snoop-studio-1.0.0.zip`（含 pyz/启动器/README/docs/pyproject）；
  - `dist/README.txt`（团队快速开始）。
- `pyproject.toml` 提供 `hci-studio`/`hci-analyzer` console scripts，`dependencies=[]`。
- `Makefile`：`test`、`test-all`、`gui-smoke`、`sample`、`bench`、`package`、`clean`。
- 启动器不要求 CLI 有 tkinter；`gui` 在无 Tk 解释器上输出安装指引而非 traceback。

## Consequences

正面：
- agent 可以 `hci-studio query <path> -q ... --json --progress never` 得到稳定 JSON。
- 团队成员解压 zip 即可运行；macOS 可双击 `.command`；CLI 可在无 Tk 环境运行。
- 单一版本来源 + 可重复构建的 dist。

代价：
- JSON 同时保留旧字段与新信封，短期有冗余；后续大版本可移除旧字段。
- 启动器用 shell 探测解释器；`install.sh` 默认写用户目录，不自动改系统 PATH。
- zip 不保留 POSIX 可执行位：若通过浏览器下载解压后 `.command` 需 `chmod +x` 或用
  `sh install.sh`；README.txt 说明。
