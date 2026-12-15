# CLI、Agent 契约与打包

## 命令

```text
hci-studio gui [PATH]                 # 显式 GUI；无参数也等价
hci-studio info PATH [--json] [--progress auto|never] [--no-dedupe]
hci-studio scan PATH [--json] [--count]
hci-studio query PATH [-q Q] [--from T] [--to T] [--offset N] [--limit N]
                    [--time-style utc|local|iso] [--json] [--fail-empty] [--no-dedupe]
hci-studio export PATH --out OUT.csv [-q Q] [--from T] [--to T] [--columns ...]
                    [--all] [--bom] [--json] [--fail-empty] [--quiet] [--progress auto|never]
hci-studio btsnooz FILE --out FILE
hci-studio selftest
```

- `PATH` 可以是文件、目录、`.zip`、`.gz`。
- 兼容：`python -m hci_analyzer PATH` 等同于 `gui PATH`。
- `--version` 输出版本。
- 退出码：`0` 成功（含 0 命中）；`1` 未预期异常；`2` 参数/格式/IO/查询错误；
  `3` `--fail-empty` 且结果为空。错误信息写 stderr。
- stdout 只放数据（人类表格/JSON/CSV）；进度只在 stderr，且默认只在 TTY 输出。
  因此 agent 可加 `--json --progress never` 得到纯净 stdout。

## 时间参数

`--from` 包含、`--to` 不包含（半开区间）：

| 形式 | 含义 |
|------|------|
| `1.5` / `+1.5s` | 相对首条记录 1.5 秒 |
| `1500ms` / `250us` | 毫秒/微秒（相对） |
| `2m` / `1h` | 分钟/小时（相对） |
| `@1767000000.5` | 绝对 Unix 秒 |
| `2026-12-15T10:00:00Z` | 绝对 ISO（UTC） |
| `2026-12-15 10:00:00` | naive ISO 按 **UTC**；其他时区请写 `+08:00` |

相对时间基于“合并/单文件索引后的第一条记录”。UI/CLI 的 `--from/--to` 优先于
query 里的 `t:`/`since:`/`until:`（文档明确为覆盖语义）。

## JSON 输出（`--json`）

成功示例（截断）：

```json
{
  "schema_version": "1.0",
  "ok": true,
  "command": "query",
  "tool": {"name": "hci_analyzer", "version": "1.0.0"},
  "path": "/abs/logs",
  "records": 17342,
  "matched": 4,
  "offset": 0,
  "limit": 2,
  "returned": 2,
  "has_more": true,
  "next_offset": 2,
  "elapsed_ms": 0.3,
  "query": "att_handle=0x0014",
  "rows": [
    {
      "file": "btsnoop_hci.log",
      "index": 18,
      "time_utc": "2025-12-29T09:20:00.050Z",
      "time_unix_ns": 1767000000050000000,
      "time_rel_ms": 50.0,
      "direction": "RX",
      "packet_type": "ACL",
      "category": "ACL_ATT",
      "subtype": "Handle Value Notification",
      "att_opcode": 27,
      "handle": 64,
      "handle_text": "0x0040",
      "att_handle": 20,
      "att_handle_text": "0x0014",
      "status": null,
      "status_text": "-",
      "gatt_uuid": ["0x2A4D", "0x1812"],
      "length": 16,
      "truncated": false,
      "summary": "ATT Handle Value Notification handle=0x0014 len=7 uuid=0x2A4D svc=0x1812"
    }
  ]
}
```

- 行字段类型化（`handle/att_handle/status` 为 int/null），并保留 `*_text` 兼容字段。
- `file` 是来源文件名（目录/zip 合并时必需）。
- 失败时 stdout 仍是单个 JSON：`{schema_version, ok:false, command, errors:[{code,message}]}`。
- `info --json` 保留旧字段（path/size/datalink/statistics/...）并新增信封字段。

## CSV

- 默认列：`record,file,time_utc,direction,packet_type,category,subtype,handle,
  att_handle,status,length,summary,delta_prev_group_ms`。
- `--columns` 见 `application/export_records.py`；`file`、`att_handle`、`gatt_uuid`、
  `att_value_hex`、`truncated`、delta/occurrence 均可选。
- `--bom` 便于 Excel；`.part` + 原子替换；取消删除半成品。

## 打包布局

```text
dist/
  HCISnoopStudio-1.0.0.zip             # 完整包：源码+测试+文档+运行产物（顶层目录）
  HCISnoopStudio-1.0.0.tar.gz          # 同上，保留 POSIX 可执行位
  hci_snoop_studio.pyz                 # 单文件，python3 <pyz> ...
  hci-studio                           # POSIX 启动器（CLI 不强依赖 tkinter）
  HCI Snoop Studio.command             # macOS 双击
  install.sh                           # ~/.local/share + ~/.local/bin 链接
  README.txt
  hci-snoop-studio-1.0.0.zip           # 轻量团队运行包（pyz+启动器+README+docs+sample）
```

完整包解压后根目录同时包含 `hci-studio`/`hci_snoop_studio.pyz`、`hci_analyzer/`、
`tests/`、`tools/`、`docs/`、`samples/demo.btsnoop`，既可立即运行也可开发/重打包。

- `python3 tools/build_dist.py` 用标准库 `zipapp` 构建，压缩；入口
  `hci_analyzer.presentation.cli:main`。
- 启动器：
  - CLI 命令（info/scan/query/export/btsnooz/selftest/--version）只要求 Python≥3.9；
  - GUI 才探测 `import tkinter`；macOS 推荐 `/usr/bin/python3` 或 `python-tk`。
- `pyproject.toml` 提供 `hci-studio` / `hci-analyzer` console scripts，`dependencies=[]`。
- `Makefile`：`test/test-all/gui-smoke/sample/bench/package/clean`。
- zip 不保留 POSIX 可执行位；浏览器下载后如 `.command` 不可执行，用
  `chmod +x` 或 `sh install.sh`。
