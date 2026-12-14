# 统一语言（Ubiquitous Language）

代码命名、UI 文案、文档必须使用下列术语。左列为英文（代码标识符），右列为中文解释。
新增概念先在此登记，再进代码。

## 捕获与文件

| 术语 | 代码 | 定义 |
|------|------|------|
| Capture | `Capture` | 一次捕获的完整领域视图：头部 + 有序记录索引 + 统计。可为单文件或合并目录。聚合根。 |
| Source File | `SourceFile` | 合并捕获中的一个原始文件（路径、大小、datalink、mtime、临时解码文件）。 |
| Merged Capture | `MergedCapture` | 目录/zip 多文件按时间归并后的 Capture；记录带 source_id/offset。 |
| Provenance | `source_label` | 每条记录来自哪个源文件；CSV `file` 列/JSON `file`/表格“文件”列。 |
| Dedupe | `dedupe` | 旋转日志重叠记录去重；文件级 SHA-256 + 记录级窗口哈希。 |
| Capture Id | `CaptureId` | 捕获身份：绝对路径 + 文件大小 + 修改时间 + 头部指纹。不参与业务判断，仅用于缓存/展示。 |
| Capture Header | `CaptureHeader` | btsnoop 文件头：magic、version、datalink。 |
| Datalink | `DatalinkType` | btsnoop 封装类型。v1 支持 `HCI_H1=1001`（无类型字节）、`HCI_H4=1002`（Android 默认，带类型字节）。 |
| Record | `SnoopRecord` | 文件中的一条记录（一个 HCI 包 + 元数据）。身份 = 从 0 开始的递增 `index`。 |
| Record Index | `RecordIndex` | 记录元数据的列式存储（offset/时间/长度/flags/facts），不是 `list[对象]`。 |
| Included Length | `included_length` | 文件中实际写入的字节数（含 H4 类型字节，可能小于原始长度）。 |
| Original Length | `original_length` | 抓包时 HCI 包的原始长度（含 H4 类型字节）。两者不等说明被截断。 |
| Drops | `drops` | 累计丢包计数（btsnoop 记录头字段）。 |
| Payload | `payload` | 记录中 HCI 包类型字节之后的字节。不常驻内存，按需从 mmap 读。 |
| Packet Type | `PacketType` | HCI 包类型：Command=0x01 / ACL=0x02 / SCO=0x03 / Event=0x04 / ISO=0x05。 |
| Direction | `Direction` | `HOST_TO_CONTROLLER`（发送，TX）或 `CONTROLLER_TO_HOST`（接收，RX）。由 flags bit0 决定。 |
| Record Kind | `RecordKind` | `DATA` 或 `COMMAND_OR_EVENT`。由 flags bit1 决定。 |
| Time Base | `TimeBase` | 时间戳约定：`YEAR_ZERO`（btsnoop 规范，Android 默认）或 `UNIX_EPOCH`（第三方工具）。 |
| Timestamp | `Timestamp` | 记录时间：原始 µs + 归一化 UTC 纳秒 + 判定出的 TimeBase。 |
| Relative Time | `relative_ms` | 相对本页/本次捕获第一条记录的时间差（毫秒），UI 可选。 |

## 解码

| 术语 | 代码 | 定义 |
|------|------|------|
| Decode | `decode` | 把字节解释为协议字段。分浅解码与深解码。 |
| Shallow Decode | `ShallowDecoder` / `RecordAnalyzer` | 索引阶段执行：只解析 HCI 头、命令/事件码、ACL 首分片的 L2CAP CID/ATT opcode，产出 Facts。必须快、无跨记录状态。 |
| Deep Decode | `ProtocolDecoder` | 详情/导出时执行：完整解析参数、L2CAP/ATT/SMP/RFCOMM/SDP 嵌套。 |
| Decoded Packet | `DecodedPacket` | 深解码结果，含 `layers` 树与原始字节。 |
| Command | `HciCommand` | HCI 命令：opcode = (OGF<<10)｜OCF，参数字节。 |
| Event | `HciEvent` | HCI 事件：event code、参数；LE Meta 事件含 subevent。 |
| ACL Fragment | `AclFragment` | ACL 数据包：12-bit handle + PB/BC flags + 数据。 |
| PB Flag | `PacketBoundary` | 0b00 首片（非自动可刷）/ 0b01 续片 / 0b10 首片（自动可刷）/ 0b11 保留。 |
| Reassembly | `AclStreamReassembler` | 按 (handle, direction) 把 ACL 分片拼成 L2CAP PDU 的过程。 |
| L2CAP PDU | `L2capPdu` | L2CAP 头（length, CID）+ payload。 |
| CID | `L2capCid` | L2CAP 通道 ID：0x0001 信令、0x0004 ATT、0x0005 LE 信令、0x0006 SMP、0x0007 BR/EDR SMP、动态通道。 |
| ATT PDU | `AttPdu` | ATT 操作码 + 参数（handle、value 等）。 |
| SMP PDU | `SmpPdu` | SMP 操作码 + 参数（配对、密钥分发）。 |
| Connection Handle | `Handle` | ACL/SCO/ISO 头的 12-bit 连接句柄。会被复用。 |
| ATT Handle | `att_handle` | ATT 属性句柄（0x0001–0xFFFF），如 HID Report value handle。与连接 handle 不同。 |
| GATT UUID | `GattUuid` | 16/128-bit GATT UUID；16-bit 会展开到 Bluetooth Base UUID 比较。 |
| ATT Value | `att_value` | ATT PDU 的值字节（通知/读响应/写请求等），可跨 ACL 分片重组。 |
| Regex Filter | `RegexFilter` | `/pattern/ims` 或裸 pattern；值/报文/UUID 正则共用。 |
| Address | `BtAddress` | 6 字节 BD_ADDR，规范显示 `AA:BB:CC:DD:EE:FF`。 |
| Connection | `ConnectionEpoch` | 一段时间内 handle 与地址的绑定：`(handle, address, start_index, end_index, role)`。 |
| Status | `Status` | HCI/命令返回状态码；0 = success。`UNKNOWN_STATUS = -1` 表示无状态字段。 |
| Category | `PacketCategory` | 单条记录的展示分类（见下）。 |
| Facts | `RecordFacts` | 索引阶段产出的紧凑事实：category、subtype code/name、status、handle、cid、summary。 |
| Summary | `summary` | 一行摘要文本，如 `ATT Write Request handle=0x0012 len=4`。 |
| Detail | `RecordDetail` | 详情 DTO：头 + 解码树 + hex + 分片范围。 |
| Hex Dump | `hex_dump` | 16 字节/行的偏移 + hex + ASCII 视图。 |

## 分类（PacketCategory）

| 枚举 | UI 文案 | 判定 |
|------|---------|------|
| `COMMAND` | HCI Command | PacketType=0x01 |
| `EVENT` | HCI Event | PacketType=0x04 |
| `ACL_ATT` | ACL · ATT | ACL 首分片，L2CAP CID=0x0004 |
| `ACL_SMP` | ACL · SMP | ACL 首分片，CID∈{0x0006,0x0007} |
| `ACL_L2CAP_SIGNALING` | ACL · L2CAP 信令 | ACL 首分片，CID∈{0x0001,0x0005} |
| `ACL_RFCOMM` | ACL · RFCOMM | ACL 首分片，CID 动态且首字节地址字段指向 RFCOMM（详情阶段确认 PSM） |
| `ACL_SDP` | ACL · SDP | 动态 CID 且 L2CAP 信令记录过该 CID 的 PSM=0x0001 |
| `ACL_OTHER` | ACL · Other | 其余 ACL |
| `SCO` | SCO | PacketType=0x03 |
| `ISO` | ISO | PacketType=0x05 |
| `VENDOR` | Vendor | 厂商事件 0xFF（0xFE 为 Reserved）或未知类型 |
| `UNKNOWN` | Unknown | 无法识别 |

> 注意：`ACL_*` 分类以「承载该 PDU 的首个 ACL 分片」为准；续片归 `ACL_OTHER` 并在摘要
> 标注 `continuation`，避免统计重复计数。RFCOMM/SDP 的判定需要 PSM 关联，索引阶段只做
> 轻量推断，详情阶段以完整信令为准。

## 查询

| 术语 | 代码 | 定义 |
|------|------|------|
| Query | `LogQuery` | 查询条件值对象：text、categories、direction、connection handle/epoch、ATT handle/range、address、GATT UUID、值/报文正则、status、time range、deep。不可变。 |
| Filter | `Filter` | UI 控件到 `LogQuery` 的映射，不是独立领域概念。 |
| Match | `QueryMatcher` | 判断一个 `RecordFacts` 是否满足 `LogQuery`。 |
| Page | `RecordPage` | 一页结果：命中索引切片 + total + page index/size。 |
| Deep Search | `deep` | 额外扫描原始 payload 的 hex 表示。 |
| Selection | `selection` | UI 选中的记录索引集合，仅用于导出。 |
| Group Delta | `delta_prev_group_ms` | 同一 `(连接 epoch, ATT handle, category)` 组内相邻匹配报文的时间差。 |
| Occurrence | `occurrence` | 匹配结果在同一组内的序号（1 起）。 |

## 架构

| 术语 | 定义 |
|------|------|
| Domain | 领域层：模型、规则、领域服务；零 IO/UI 依赖。 |
| Application | 应用层：用例编排、事务边界（此处为索引/查询生命周期）、DTO。 |
| Infrastructure | 基础设施层：btsnoop/mmaps/CSV/设置等适配器。 |
| Presentation | 表现层：tkinter GUI 与 CLI。 |
| Port | 领域/应用定义的接口（`typing.Protocol`），由基础设施实现。 |
| Adapter | 端口的具体实现，如 `BtsnoopReader`、`CsvExporter`。 |
| Session | `CaptureSession`：应用层对「已打开捕获」的运行时句柄，持有索引与统计。 |
| Disk Index | `MmapRecordIndex` | 列写入临时文件后 mmap 的索引；G 级日志默认模式。 |
| Diagnostics | `top_errors` | 按 status/类别/子类型聚合的错误摘要。 |
| Saved Query | `saved_queries` | 用户持久化的筛选状态（搜索/ATT/UUID/时间/类别等）。 |
