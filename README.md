# HCI Snoop Studio

纯 Python 标准库（tkinter）实现的 Android 蓝牙 HCI 日志（btsnoop / `btsnoop_hci.log`）
分析器：快速解析、搜索、分类统计，并按需导出 CSV。

> 设计主线为 DDD（领域驱动设计）：`domain → application → infrastructure → presentation`
> 单向依赖，业务规则不依赖 tkinter 与文件格式。所有调研结论、协议细节与设计取舍见
> [`docs/`](docs/README.md)。

## 功能

- 读取 btsnoop（magic `btsnoop\0`，datalink **1001 H1 / 1002 H4**），支持 Android
  `.log` / `.last` / bugreport 里的 `btsnooz`（v1/v2，自动识别）
- **文件夹/多文件导入**：目录、bugreport `.zip`、`.gz`；按时间 k 路归并、旋转日志去重、
  跨文件连接 epoch/GATT 学习、导出带来源文件 `file` 列
- **时间范围过滤/导出**：GUI 时间行；CLI `--from/--to`（`+1.5s`/`1500ms`/`@unix`/ISO）
- 识别 HCI Command / Event / ACL / SCO / ISO；解析常用 opcode、event、LE Meta 子事件
- ACL 上解析 L2CAP、ATT、SMP、SDP/RFCOMM 关键字段；详情视图跨分片重组
- 记录表虚拟分页、按类别/方向/连接/时间/状态筛选
- 自由文本 + 结构化查询（`opcode:0x2006`、`handle:0x40`、`addr:AA:BB:..`、`status!=0`、
  `t:1.2-3.4`、`len:>=16`、`deep`）
- **GATT/HID 筛选**：`att_handle:0x0014` / `0x10-0x1f`、`uuid:2a4d`、`uuid:/2a4/`、
  `value:/temp=3\d/`、`regex:/1B12/`；可按连接 + 属性 handle 直接导出某个 HID report
- **时间差导出**：`delta_prev_ms`、`delta_prev_group_ms`（同连接+ATT handle 组内）、
  `delta_first_ms`、`occurrence`，直接看 HID 报告周期
- 单条记录分层解码树 + Hex 视图
- 分类统计、错误计数、连接（handle ↔ BD_ADDR，处理 handle 复用）
- CSV 导出：全部 / 当前筛选 / 选中；列可选，流式写出
- **G 级日志**：≥200 MB 自动磁盘 mmap 列索引；懒空查询、时间 bisect 裁剪、文本分块取消、
  进度/ETA；后台索引可取消
- **现代化界面**：Aurora 主题（渐变品牌头、卡片布局、统一控件样式、深色 Hex 终端、类别色/选中态）
- **团队协作**：问题摘要（错误 Top/截断，双击过滤）、最近打开、保存/加载查询、F1 语法帮助
- **Agent CLI**：`scan/info/query/export --json` 稳定 JSON、typed 字段、`--offset/--limit`、
  明确退出码；打包为 `dist/hci_snoop_studio.pyz` + 启动器 + 团队 zip

## 运行

本项目**不依赖任何第三方 Python 包**。GUI 需要解释器自带 `tkinter`；CLI 只需要
Python 3.9+（没有 tkinter 也能跑）。

```bash
./run.sh                                  # GUI（自动挑选带 tkinter 的解释器）
./run.sh samples/demo.btsnoop             # GUI 直接打开文件
/usr/bin/python3 -m hci_analyzer samples/demo.btsnoop
```

macOS 上若 Homebrew Python 报 `No module named _tkinter`，GUI 用系统 Python，或
`brew install python-tk@3.14`；CLI 用任意 `python3` 即可。

### 命令行 / Agent

```bash
python3 -m hci_analyzer scan  <目录或zip> --json
python3 -m hci_analyzer info  <目录或文件> --json
python3 -m hci_analyzer query samples/demo.btsnoop -q "uuid:1812 value:/0100/" --json --progress never
python3 -m hci_analyzer export <目录或文件> --out out.csv --query "att_handle:0x0014" --from +0.055s --to +0.065s --columns file,index,time_utc,att_handle,delta_prev_group_ms,att_value_hex
python3 -m hci_analyzer btsnooz bugreport.txt --out decoded.btsnoop
python3 -m hci_analyzer selftest
```

- `query --json` 行字段类型化（`handle/att_handle/status` 为 int/null），带 `file`、`time_unix_ns`、
  `gatt_uuid`、`offset/limit/returned/next_offset`；失败也输出 JSON envelope。
- 退出码：0 成功；2 参数/格式/IO/查询错误；3 `--fail-empty` 且为空。
- stdout 只放数据；进度只在 stderr（默认仅 TTY）。

## 文件夹 / zip / 时间

- GUI：“文件夹…”按钮，或“文件 → 打开文件夹…”。目录内 `btsnoop_hci.log`、`.last`、
  `.filtered`、`btsnooz_hci.log`、`.zip`、`.gz` 会按时间归并，notes 显示合并/去重信息。
- 时间范围：GUI 第三行“从/到”，或 CLI `--from/--to`；相对首条（`+1.5s`、`1500ms`、`2m`）
  或绝对（`@1700000000`、`2026-12-15T10:00:00Z`；naive ISO 按 UTC）。半开区间。
- 问题摘要：“分析 → 问题摘要…”，错误 Top 双击按 status 过滤；截断记录黄色标记。
- 保存查询：“查询 → 保存当前查询…”，完整保存搜索/高级筛选/时间/类别/方向/错误开关。

## 按 HID / GATT 条件导出

GUI：顶部“连接”选链路 → 高级筛选行填 `ATT Handle: 0x0014`（或范围
`0x0010-0x001f`）→ 导出 CSV。导出列勾选 `att_handle`、`att_value_hex`、
`delta_prev_group_ms`、`occurrence` 即可直接看 HID 报告周期。

CLI 等价写法：

```bash
# 某连接中 HID report value handle 0x0014 的全部报文 + 同组时间差
python3 -m hci_analyzer export samples/demo.btsnoop --out hid.csv --query "handle:0x40 att_handle:0x0014 att_opcode:0x1b" --columns index,time_utc,att_handle,delta_prev_group_ms,occurrence,att_value_hex

# GATT UUID 精确匹配（16-bit 走索引）或正则匹配（扫描 payload）
python3 -m hci_analyzer export samples/demo.btsnoop --out uuid.csv --query "uuid:2a4d"
python3 -m hci_analyzer export samples/demo.btsnoop --out uuid_re.csv --query "uuid:/2a4/"

# UUID + ATT value 正则（hex/ASCII 都可）
python3 -m hci_analyzer export samples/demo.btsnoop --out v.csv --query "uuid:2a4d value:/^01/" --columns index,att_handle,att_value_hex,summary
```

时间差列：

- `delta_prev_ms`：与上一条**匹配结果**的时间差；
- `delta_prev_group_ms`：同组（连接 epoch + ATT handle + opcode）上一条的时间差，
  不会把 HID 通知和同一 handle 的读/写混在一起；
- `delta_first_ms`：同组首条起的时间差；`occurrence`：同组序号。

`uuid:` 会使用发现阶段学到的“特征 value handle → UUID / service 范围 → UUID”映射，
所以 `uuid:2a4d` 能选中后续 HID 通知，`uuid:1812` 能选中整个 HID 服务下的 ATT 流量。
映射按记录顺序学习：发现报文**之前**的数据不会回填 UUID（真实日志通常先发现后通信）。

demo 的 4 条 HID 通知导出后 `delta_prev_group_ms` 为 `10.000`。

## 打包分发

```bash
python3 tools/build_dist.py
# dist/
#   HCISnoopStudio-1.0.0.zip      完整包（源码+测试+文档+可运行 pyz/启动器，顶层目录）
#   HCISnoopStudio-1.0.0.tar.gz   同上，POSIX 权限（保留可执行位）
#   hci-snoop-studio-1.0.0.zip    轻量团队运行包（pyz+启动器+README+docs+样例）
#   hci_snoop_studio.pyz          单文件运行：python3 dist/hci_snoop_studio.pyz selftest
#   hci-studio                    启动器（CLI 无需 tkinter；GUI 才探测）
#   HCI Snoop Studio.command      macOS 双击
#   install.sh                    安装到 ~/.local/bin/hci-studio
```

解压完整包后：
```bash
unzip dist/HCISnoopStudio-1.0.0.zip
cd HCISnoopStudio-1.0.0
./hci-studio                          # GUI
./hci-studio selftest                 # CLI 冒烟
python3 -m unittest discover -s tests # 109 个测试
```

也可 `pip install .`（`dependencies=[]`）获得 `hci-studio` / `hci-analyzer` console scripts。
`make test-all`、`make package`、`make bench` 为常用入口。

## 测试

```bash
python3 -m unittest discover -s tests -v       # 109 个用例，Python 3.9 / 3.14 均通过
/usr/bin/python3 tools/gui_smoke.py            # 需要桌面会话
python3 tools/bench_index.py --records 1000000 # 性能基准
```

实测（1M 条合成日志，内存模式）：索引 5.0 s，文本查询 0.28 s，结构化查询 <50 ms，
CSV 31 万行/s，实际打开内存约 228 MB；磁盘模式 5.7 s。5M 条磁盘模式：索引 28.9 s，
文本查询 1.5 s。详见 [`docs/05-detailed-design/performance.md`](docs/05-detailed-design/performance.md)。

## 目录

```
hci_analyzer/
  domain/          领域层：实体、值对象、协议表、领域服务、仓储端口（无 IO/UI）
  application/     应用层：用例编排、DTO、时间格式化
  infrastructure/  基础设施：btsnoop/btsnooz 读取、列式索引、CSV、设置
  presentation/    tkinter GUI 与 CLI
tests/             unittest + 合成 btsnoop 构造器
tools/             样例生成、性能基准、GUI 冒烟、dist 构建
dist/              打包产物（pyz/启动器/团队 zip）
docs/              需求、调研、领域模型、架构、ADR、详细设计
samples/           demo.btsnoop（生成）；external/ 为下载样例（gitignore）
```

## 已知限制

- H1（1001）无类型字节，SCO 无法与 ACL 区分（按 ACL 归类）。
- SDP BER、RFCOMM 帧只做分类与原始字节展示，不做完整语义解析。
- ISO 支持头部/字段展示，不做跨分片 SDU 重组。
- btsnooz 的时间戳字段历史命名混乱，按 AOSP `btsnooz.py` 的微秒语义处理。
- GATT UUID 提取是启发式：索引只保留报文第一个 16-bit UUID；厂商私有发现格式
  可能需用 `uuid:/regex/` 或 `value:` 的 payload 路径。
- 分页而非连续滚动；每页默认 1000 行（可调 500–5000）。
- 目录归并假设单文件基本按时间有序；记录级去重窗口 100k；最多 256 个源文件。
- 首次打开 G 级日志仍为单线程 ~200k 条/s（有进度/ETA/取消）；尚未做持久化 `.hciidx`
  缓存、摘要 interning、首屏预览模式与 postings 倒排（见性能文档路线图）。
- ZIP 不保留 POSIX 可执行位：浏览器下载后 `.command` 可能需 `chmod +x` 或 `sh install.sh`。

## 文档

从 [`docs/README.md`](docs/README.md) 开始。关键决策见
[`docs/04-architecture/adr/`](docs/04-architecture/adr/)；文件夹归并见
[`folder-merge.md`](docs/05-detailed-design/folder-merge.md)，CLI/打包见
[`cli-and-packaging.md`](docs/05-detailed-design/cli-and-packaging.md)。
