# 用户故事与验收标准

角色：
- **协议工程师 / 蓝牙 App 开发者**（主要用户）：定位连接、配对、GATT 交互问题。
- **测试 / 现场支持**：拿到用户手机日志后快速筛选、导出给研发。
- **自动化脚本**（次要用户）：用 CLI 做统计与导出。

约束（全局）：
- C1 仅使用 Python 标准库，不引入 pip 包。
- C2 兼容 Python 3.9（本机唯一带 tkinter 的解释器），不得使用 3.10+ 语法。
- C3 200 MB / 100 万条记录级日志可打开，UI 操作不阻塞。
- C4 不修改原始日志，不联网。
- C5 跨平台（macOS 优先，Windows/Linux 理论可用）。

---

## US-1 打开日志

**作为**协议工程师，**我想要**直接打开 Android 的 `btsnoop_hci.log`（以及 `.last`），
**以便**马上看到这次抓包的基本信息。

验收：
- 文件选择器支持 `.log` / `.btsnoop` / `.last` / 任意扩展名。
- 打开后显示：文件大小、记录数、时间范围、datalink 类型、丢包计数、格式诊断。
- 非 btsnoop 文件给出明确错误（magic/版本/datalink 不支持），不崩溃。
- 损坏/截断的尾记录不导致整体失败；统计里报告「跳过 N 条」。

## US-2 浏览与分页

**作为**用户，**我想要**像抓包软件一样逐页浏览记录，**以便**在不卡顿的前提下看大文件。

验收：
- 表格列：`# / 时间 / Δms / 方向 / 类别 / 摘要 / Handle / 状态 / 长度`。
- 每页行数可选（500/1000/2000/5000），首/上/下/尾页跳转，显示 `第 x / y 页`。
- 10 万条以上日志翻页 < 100 ms（索引完成后的稳态）。
- 行按类别着色；错误状态（status != 0）高亮。

## US-3 筛选

**作为**用户，**我想要**按类别、方向、连接、状态、时间范围组合筛选，**以便**缩小范围。

验收：
- 类别多选：Command / Event / ACL-ATT / ACL-SMP / ACL-L2CAP / ACL-RFCOMM / ACL-Other / SCO / ISO / Vendor。
- 方向：全部 / Host→Controller / Controller→Host。
- 连接：从已解析的 handle + BD_ADDR 列表中选择；支持只显示 `status != 0`。
- 时间范围：绝对时间或相对起点的毫秒区间。
- 筛选条件变化后 300 ms 内刷新结果；结果总数实时显示。

## US-4 搜索

**作为**用户，**我想要**既能用自由文本，又能用结构化条件搜索，**以便**快速定位
`ATT Write`、某个 opcode、某个 handle 或某个地址。

验收：
- 自由文本大小写不敏感，匹配摘要、名称、地址、handle 文本。
- 结构化语法至少支持：`opcode:0x2006`、`event:0x3e`、`handle:0x0040`、
  `att_handle:0x0014`、`att_handle:0x10-0x1f`、`uuid:2a4d`、`uuid:/2a4/`、
  `value:/temp=3\d/`、`regex:/1B12/`、`addr:AA:BB:CC:DD:EE:FF`、`status!=0`、
  `dir:tx|rx`、`cat:att`、`t:1.234-2.000`（秒）。
- 多条件为 AND；未知键给出提示而不是静默忽略。
- 「深度搜索」开关：额外扫描原始 payload 的十六进制文本；后台执行、可取消、有进度。
- 搜索在 100 万条索引上（非深度）< 1 s；深度搜索有进度且可取消。

## US-5 查看详情

**作为**协议工程师，**我想要**看单条记录的分层解码和原始字节，**以便**确认字段值。

验收：
- 详情树：`HCI → L2CAP → ATT/SMP/...` 层级；未知字段保留 `raw` 节点。
- Hex 视图 16 字节/行，带偏移；可复制选中行的原始 hex。
- ACL 分片在详情中跨记录重组（同一 handle + 方向，PB=first 到 PB=complete），
  并标注「该 PDU 由 #a–#b 共 n 条分片组成」。
- Command Complete/Status 能显示其对应的 command opcode/name 与 status。
- 大 payload 详情渲染 < 200 ms（最多展示前 64 KiB，其余提示截断）。

## US-6 分类统计

**作为**用户，**我想要**看到日志的类别分布与错误摘要，**以便**判断问题大致在哪一层。

验收：
- 统计：各类别记录数、命令/事件 Top N、非零 status 计数、连接数、LE 广播包数。
- 统计可一键转为筛选（点击某类别即过滤）。
- 数值与当前文件一致；空文件/纯 ACL 文件不报错。

## US-7 连接关联

**作为**协议工程师，**我想要**把 ACL handle 与 BD_ADDR 关联起来，**以便**知道哪条链路是谁。

验收：
- 从 `Connection Complete` / `LE Connection Complete` / `Connection Request` 等事件建立
  `handle ↔ address` 映射。
- 处理 handle 复用：按时间分段（ConnectionEpoch），同一 handle 在不同时间段可指向不同地址。
- 连接列表显示：handle、地址、角色（central/peripheral 若可得）、起止记录号、包数。
- 无法解析地址时显示 `unknown`，不猜测。

## US-8 导出 CSV

**作为**测试/支持，**我想要**只导出当前筛选结果或选中行，**以便**发给同事或做二次分析。

验收：
- 范围：全部 / 当前筛选 / 当前选中；默认当前筛选。
- 列可选：序号、UTC/本地/相对时间、方向、包类型、类别、子类型、摘要、连接 handle、
  ATT handle、GATT UUID、ATT 值 hex、L2CAP CID、status、长度、丢包、raw hex、
  以及 delta/occurrence 时间差列。
- UTF-8（带 BOM 可选，默认无 BOM）、RFC 4180 转义、流式写入。
- 导出 100 万行不耗尽内存；显示进度、可取消；完成后给出路径与行数。
- 导出内容与表格筛选语义一致（同一 `LogQuery`）。

## US-9 时间显示

**作为**用户，**我想要**在 UTC / 本地时间 / 相对时间之间切换，**以便**和手机日志、其他工具对齐。

验收：
- 时间列支持 UTC、本地、相对首条（ms）。
- 正确识别 btsnoop 的两种时间戳约定（Android 默认的 year-0 µs 与第三方工具的 Unix epoch µs），
  在状态栏标注识别结果；无法判定时按 Unix epoch 并标注「推测」。
- 复制时间可得到 ISO-8601（毫秒）。

## US-10 健壮性与可维护性

**作为**维护者，**我想要**领域逻辑与 UI/文件格式解耦，**以便**后续加 pcap、H4、btsnooz。

验收：
- `domain/` 不 import `tkinter`、`mmap`、`csv`、`application`、`infrastructure`。
- 协议解码、查询匹配、统计可用 `unittest` 无 GUI 测试。
- 新增一种包类型只需扩展解码表与 `ProtocolDecoder`，不改 UI。
- 提供 `python -m hci_analyzer selftest` 做端到端冒烟。

## US-11 按 GATT/HID 条件导出并给出时间差

**作为**协议工程师，**我想要**只导出某个连接里某个 ATT 属性 handle（如 HID Report
value handle）的数据，或某个 GATT UUID/值正则匹配的报文，**以便**分析 HID 报告周期、
GATT 交互间隔，并把结果交给同事。

验收：
- 高级筛选行/搜索语法支持：
  - `handle:0x0040` 或 `epoch:3` 选连接；
  - `att_handle:0x0014`（精确）或 `att_handle:0x0010-0x001f`（范围）；
  - `uuid:1812` / `uuid:2a4d`（16-bit，含完整 Base UUID 写法）或 `uuid:/2a4/`（正则）；
  - `value:/temp=3\d/`（ATT value：hex 小写/大写/带空格/ASCII，支持 `/.../i`）；
  - `regex:/1B12/`（摘要 + 原始 payload hex/ASCII）。
- 所有条件 AND；`uuid`/`value` 只匹配 ATT 记录。
- 发现响应（特征声明/服务范围）出现后，后续同 handle 的业务报文继承 character UUID /
  service UUID，因此 `uuid:2a4d` 能导出 HID report 通知，`uuid:1812` 能导出整个
  HID 服务下的 ATT 流量。
- 导出列可选：`att_handle`、`gatt_uuid`、`att_value_hex`、
  `delta_prev_ms`、`delta_prev_group_ms`、`delta_first_ms`、`occurrence`。
- `delta_prev_group_ms` 是同一 `(连接 epoch, ATT handle, category)` 组内相邻匹配报文
  的时间差；无 ATT handle 时按 `(epoch, category, subtype)` 分组。
- 例：`handle:0x40 att_handle:0x0014` 导出应直接得到 HID report handle 的通知间隔。
- 长写/长读的 ATT value 会先做 ACL 分片重组；无法重组时明确标注而不是给错值。
- 非法 UUID/正则给出具体错误，不静默忽略。


## US-12 时间范围过滤与导出

**作为**用户，**我想要**按相对/绝对时间窗口过滤并导出，**以便**只看某个复现窗口。

验收：
- GUI 有“从/到”时间输入；CLI 有 `--from/--to`。
- 相对：`1.5`/`+1.5s`/`1500ms`/`2m`/`1h`；绝对：`@unix`、`2026-12-15T10:00:00Z`、
  naive ISO 按 UTC。
- 半开区间 `[from,to)`；起点≥终点报错。
- 时间过滤与连接/ATT/UUID/正则/错误等条件 AND；导出复用同一语义。
- 单调时间索引用 bisect 裁剪候选，不再全表扫描。

## US-13 文件夹 / bugreport 导入

**作为**测试/支持，**我想要**直接打开一个目录或 bugreport zip，**以便**不用手工拼接日志。

验收：
- 目录递归发现 btsnoop/btsnooz/bugreport-txt/zip/gz；无捕获时明确报错。
- 多文件按归一化时间 k 路归并；旋转日志重叠记录去重；完全相同的文件跳过。
- 连接 epoch/GATT 学习跨文件生效；记录保留来源文件名。
- GUI“打开文件夹…”、CLI `info/query/export/scan <目录或zip>` 均可用。
- `.last`/`.filtered`/混合 H1/H4/混合时间戳有 notes。

## US-14 Agent 友好 CLI

**作为** agent/脚本，**我想要**稳定 JSON、分页和明确退出码，**以便**自动筛选/导出。

验收：
- `scan/info/query/export --json` 输出单个 JSON，含 `schema_version/ok/command/tool`；
  失败时 stdout 也是 JSON。
- `query` 支持 `--offset/--limit`、`next_offset`、typed `handle/att_handle/status`、
  `file` 来源、`time_unix_ns`、`gatt_uuid`。
- stdout 只有数据；进度只在 stderr（TTY）；`--progress never` 静默。
- 退出码 0/1/2/3；坏查询/坏时间在索引前报错。
- `--from/--to`、`--no-dedupe`、`--columns`、`--fail-empty` 可用。

## US-15 G 级日志性能

**作为**平台用户，**我想要**几百 MB～G 级日志能加载/查询/翻页，**以便**团队日常分析。

验收：
- ≥200 MB 自动使用磁盘 mmap 列索引；`HCI_INDEX_MODE=disk|memory|auto` 可强制。
- 索引/查询/导出后台可取消；GUI 显示百分比/条数/ETA。
- 空查询不物化全部命中；时间过滤用 bisect 裁剪；文本扫描可分块取消。
- 1M 内存模式 ≤6 s；1M 磁盘模式 ≤8 s；5M 磁盘模式 ≤35 s（本机目标）。
- 页面 1000 行渲染 <100 ms；导出流式 O(1) 内存。

## US-16 团队可用性

**作为**团队成员，**我想要**快速定位问题并复用查询，**以便**不必记语法/重复劳动。

验收：
- “分析 → 问题摘要”显示错误码 Top 与截断计数，双击按 status 过滤。
- 最近打开；保存/加载查询（搜索、ATT、UUID、值正则、时间、类别等）。
- F1 查询帮助；未知 key 给出相近建议。
- 截断记录黄色标记/统计；无 Connection Complete 时推断 epoch。
