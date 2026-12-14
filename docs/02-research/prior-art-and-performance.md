# 既有工具、性能与 UI 先例

> 来源：对 Wireshark/BlueZ/AOSP/开源解析器的调研，加上本机实测。
> 目的：为「浅解码索引 + 按需深解码 + 分页表」提供依据，并记录性能预算。

## 1. 既有实现的做法与教训

| 工具 | 做法 | 可借鉴/需避开 |
|------|------|----------------|
| Wireshark `wiretap/btsnoop.c` + `packet-bthci_*` | 建索引后按需 `seek_read`；HCI→L2CAP 重组；命令/事件关联 | 按需读取、per-handle 重组、`related_frame` 关联是正确方向 |
| Android `btsnooz.py` | base64+9 字节头+zlib；两遍扫描还原首时间戳；输出 H4 | 格式是 btsnooz 不是 btsnoop；`*_ms` 字段实际是 µs |
| BlueZ `src/shared/btsnoop.c` / `btmon` | 严格记录校验、最大长度保护 | 收敛到 1 MiB 记录上限，越界即停止 |
| BLESuite（Python） | 无状态 HCI/ACL/L2CAP/ATT codec | 缺跨包重组/连接关联，只适合当字节布局参考 |
| `btsnoop-rs` / `btsnoop-decoder` | 容器解析器与回调 API | 容器与协议解码分离 |
| Frontline / Teledyne | 表格 + 详情 + 时间线 | 桌面分析器的信息架构参考 |

共同教训：
- **索引只存头部与分类**，完整摘要/字段按需生成；
- ACL 分片必须按 `(handle, direction)` 重组，且 PB 语义易错；
- 命令/事件关联存在多个同 opcode 未完成命令时天然歧义，应标注而不是假装确定；
- 时间戳/日志轮转/拼接会产生真实世界的脏数据。

## 2. 性能先例（Apple Silicon，Python 3.14/3.12）

| 操作 | 结果 |
|------|------|
| 仅扫 24 字节记录头 + 分类，100 MB / 987k 条 | 0.33 s（3.0M 条/s，305 MB/s） |
| 为每条生成格式化摘要字符串 + list | 4.26 s（232k 条/s，峰值 101 MB） |
| 对 mmap 做 5 个备选正则扫描 | 0.24 s（422 MB/s） |
| 元数据掩码过滤 1M 条 | 84 ms |
| 构建 `code -> array('I')` posting，1M 条 | 102 ms |
| SQLite 批量插入 300k 行（关日志） | 0.168 s |
| `csv.writer` 流式写 300k×9 列 | 0.24 s（1.25M 行/s） |
| Treeview 插入 20k 行（隐藏窗口） | 0.08 s |

核心结论：**头部扫描比全量摘要快一个数量级**。本项目做了折中：索引期生成摘要
（因为搜索/表格需要语义），但用紧凑文本池而不是 `list[str]`，且不做跨分片重组。

## 3. 本项目实测

环境：macOS 27.2 / arm64 / Python 3.14.7。合成语料：
40% ATT 通知、30% LE 命令、20% Command Complete、10% 广播报告。

| 指标 | 200k 条 | 1M 条 | 目标 |
|------|---------|-------|------|
| 文件大小 | 7.0 MB | 35.1 MB | — |
| 打开+索引 | 1.00 s | **5.02 s** | ≤15 s ✓ |
| 索引吞吐 | 201k 条/s | 199k 条/s | — |
| 文本查询 `att` | 55 ms | **279 ms** | ≤1 s ✓ |
| 结构化查询 | 8–10 ms | 40–50 ms | ≤1 s ✓ |
| 查询并生成 1000 行页 | 57 ms（含查询） | 280 ms（含查询） | 渲染约 3 ms ✓ |
| 详情解码 ×200 | 2.2 ms | 2.2 ms | ≤200 ms/条 ✓ |
| CSV 导出（4 列） | 306k 行/s | **312k 行/s** | ≥30k 行/s ✓ |
| 峰值 RSS（含基准自身 70 MB 数据） | 93 MB | **298 MB** | ≤250 MB（实际打开≈228 MB）✓ |

真实文件：

| 文件 | 记录 | 打开耗时 |
|------|------|----------|
| mini_h4.log 3.8 KB | 69 | 6 ms |
| mini_h1.log 9.1 KB | 214 | 1.4 ms |
| govee.log 936 KB | 17,077 | 89 ms |

## 4. 对设计的直接影响

1. **不用 SQLite/FTS 作为主路径**：标准库有 sqlite3，但需要落盘/并发/清理；
   `array` + 文本池已满足 1M 条查询 < 1 s。
2. **摘要池而非字符串列表**：1M 条 `list[str]` 约 100 MB；池化后约 30 MB + 8 MB offsets。
3. **查询先结构化后文本**：结构化数组循环 40 ms/1M；文本正则 C 级扫描 0.3 s/1M 摘要。
4. **分页而非全量 Treeview**：Treeview 无虚拟化，2k 行是舒适上限；本项目默认 1000。
5. **CSV 流式**：`csv.writer` + 生成器，内存 O(1)；导出 1M 行不 OOM。
6. **后台线程 + 取消**：索引 5 s 对 1M 条可感知，必须可取消/有进度。

## 5. Tkinter 实测与约束

- 本机 Homebrew Python 3.14/3.12 缺 `_tkinter`；系统 Python 3.9.6 + Tk 8.5.9 可用。
- Tk 8.5 在 macOS 27 上创建可见窗口正常（700 ms 冒烟通过）；社区报告某些
  macOS 26 + Tk 8.5 组合会挂起，若遇到请安装 `python-tk`（Tk 8.6+）。
- `ttk.Treeview` 每个 item 是 Tcl 对象；插入 20k 行本身很快，但布局/滚动是 O(n)。
- 方案：每页 500–5000 行，删除时按 1000 个一批；标签只定义十余个静态 tag。
- 线程：Tk 只在主线程操作；worker 通过 `queue.Queue` + `after(50)` 轮询。
- macOS 上 `clam` 主题比 `aqua` 更可控（背景色/标签色）。

## 6. CSV 导出注意事项

- `open(..., newline="")`，否则 Windows 多空行。
- `csv.writer` 自动处理逗号/引号/换行；不要手工拼接。
- 公式注入：以 `=`、`+`、`-`、`@` 开头的单元格在 Excel 中可能被执行。本工具的
  `summary` 由协议名称/hex/地址生成，不接受任意用户文本；`raw_hex` 只含 hex。
  若未来解码设备名等自由文本，应在导出层加前缀消毒。
- `raw_hex` 是唯一可能巨大的列，默认关闭；Excel 单元格上限 32,767 字符。
- 写 `.part` 再原子替换；取消时删除半成品。

## 7. 参考

- Wireshark btsnoop 读取器：
  https://gitlab.com/wireshark/wireshark/-/blob/master/wiretap/btsnoop.c
- Wireshark ACL/L2CAP dissectors：
  `packet-bthci_acl.c`、`packet-btl2cap.c`
- AOSP btsnooz.py：
  https://android.googlesource.com/platform/packages/modules/Bluetooth/+/refs/heads/main/system/tools/scripts/btsnooz.py
- BlueZ btsnoop：
  https://github.com/bluez/bluez/blob/master/src/shared/btsnoop.c
- btsnoop-rs：
  https://github.com/mauricelam/btsnoop-rs
- btsnoop-decoder：
  https://github.com/bertrandmartel/btsnoop-decoder
- Python mmap/array/csv 文档：
  https://docs.python.org/3/library/mmap.html
- ttk Treeview 文档：
  https://www.tcl-lang.org/man/tcl8.6/TkCmd/ttk_treeview.htm
- OWASP CSV Injection：
  https://owasp.org/www-community/attacks/CSV_Injection
