# 领域模型

## 限界上下文

本项目只有一个核心限界上下文：**HCI 捕获分析（HCI Capture Analysis）**。
不引入微服务/多上下文映射，避免为桌面单机工具制造无谓复杂度；但上下文内部按
「捕获 → 解码 → 查询 → 导出」划分子域。

```
┌──────────────────────────── HCI Capture Analysis ────────────────────────────┐
│                                                                              │
│  ┌──────────────┐   ┌────────────────┐   ┌──────────────┐   ┌────────────┐  │
│  │ Capture      │   │ Decoding       │   │ Exploration  │   │ Export     │  │
│  │ Ingestion    │──▶│ (core)         │──▶│ (query/stat) │──▶│ (CSV)      │  │
│  └──────────────┘   └────────────────┘   └──────────────┘   └────────────┘  │
│         │                    │                   │                   │       │
└─────────┼────────────────────┼───────────────────┼───────────────────┼───────┘
          ▼                    ▼                   ▼                   ▼
   filesystem (ACL)      Bluetooth Core Spec    user intent        filesystem (ACL)
```

- **Decoding 是核心子域**：协议知识密度最高，是产品差异点。领域层必须完整拥有它。
- Capture Ingestion / Exploration / Export 是支撑子域。
- GUI、文件 IO、时间格式化是通用子域，放在基础设施/表现层。

外部系统：文件系统、操作系统时区、剪贴板。没有网络、没有设备连接。

## 聚合

### Aggregate: `Capture`

聚合根。代表一个已索引的 btsnoop 文件。

```
Capture
├─ id: CaptureId                 (VO)
├─ header: CaptureHeader         (VO)
├─ record_index: RecordIndex     (实体集合，按 index 排序)
├─ connections: [ConnectionEpoch] (VO/实体，派生)
└─ statistics: CaptureStatistics (VO)
```

**不变量**
1. `record_index` 的 index 从 0 连续递增；`index` 即文件记录序号。
2. 每条记录的 `included_length ≤ original_length`（若违反，记录仍保留但标记 `length_anomaly`）。
3. `timestamp` 允许非单调；不强制排序，统计中报告 `out_of_order_count`。
4. `connections` 中同一 handle 的 epoch 时间区间不得重叠（由解析顺序保证）。

**行为**
- `record_at(index) -> SnoopRecord`
- `records_in(range) -> Iterable[SnoopRecord]`
- `connection_for(handle, index) -> ConnectionEpoch | None`
- `contains(index) -> bool`

> `RecordIndex` 在实现上是列式数组 + 文本池（见 ADR-0004），但领域上它就是
> 「有序记录元数据集合」，不暴露数组细节给应用层。

### Entity: `SnoopRecord`

身份 = `index`。它不是一个常驻内存的大对象；领域模型描述的是「记录是什么」，
基础设施负责按 index 从 mmap 取字节。

```
SnoopRecord
├─ index: int
├─ header: RecordHeader
│   ├─ original_length:int
│   ├─ included_length:int
│   ├─ flags: RecordFlags {direction, kind, drops}
│   └─ timestamp: Timestamp {raw_us, utc_ns, time_base}
├─ packet_type: PacketType
└─ facts: RecordFacts          (索引阶段产出的派生事实)
```

`payload` 不放入实体：它是仓储按需读取的字节流，避免百万级记录常驻内存。

### Entity: `ConnectionEpoch`

身份 = `(handle, start_index)`。handle 会被控制器复用，因此不能用 handle 单独标识连接。

```
ConnectionEpoch
├─ handle: Handle
├─ address: BtAddress | None
├─ role: Central | Peripheral | Unknown
├─ start_index / end_index: int
└─ evidence: str          # 来源事件，如 "LE Connection Complete"
```

**不变量**：同一 handle 的 epoch 区间互不重叠；`end_index ≥ start_index`。
地址未知时保留 `None`，不用 `00:00:00:00:00:00` 冒充。

## 值对象

| VO | 字段 | 规则 |
|----|------|------|
| `CaptureId` | path, size, mtime_ns, header_fingerprint | 相等性按全部字段 |
| `CaptureHeader` | version, datalink | datalink 仅允许 1001/1002（v1） |
| `RecordFlags` | raw:int, direction, kind, drops | direction/kind 由 bit0/bit1 解析 |
| `Timestamp` | raw_us, utc_ns, time_base, inferred:bool | 归一化后 UTC；显示层再转本地 |
| `PacketType` | code:int, name:str | 未知 code 保留并显示 `0xNN` |
| `Handle` | value:int (0..0x0FFF) | 越界即数据错误，标记 anomaly |
| `BtAddress` | six bytes | 显示大写冒号分隔；比较按字节 |
| `L2capCid` | value:int | 固定 CID 有名称表 |
| `GattUuid` | value_128, is_16, short | 小端解析；16-bit 展开 Base UUID；`label/canonical` 展示 |
| `GattUuidFilter` | exact_128/exact_short/regex | 精确 16-bit 可走索引；正则/128-bit 需 payload |
| `RegexFilter` | pattern, flags(i/m/s) | 惰性编译并缓存；解析时校验 |
| `Status` | value:int | 0=success；-1=无状态 |
| `TimeRange` | start_ns, end_ns, start_relative, end_relative | 半开区间；每端可相对首条或绝对 UTC |
| `MergedSource` | path, size, datalink, mtime, temp_file | 合并捕获的源文件元数据 |
| `LogQuery` | text, categories, direction, handle/epoch, att_handle(range), address, gatt_uuid, value_regex, packet_regex, status, range, deep | 不可变；`replace()` 返回新实例；`needs_payload` 决定是否读 payload |
| `RecordFacts` | category, subtype_code, subtype_name, status, handle, cid, summary, flags | 索引期生成，只读 |
| `CaptureStatistics` | counts by category, top opcodes/events/att/errors, truncated, connections, time span, skipped | 只读快照 |
| `RecordPage` | indices, total, page, page_size | 计算属性 `page_count` |

## 领域服务

| 服务 | 职责 | 是否有状态 |
|------|------|-----------|
| `ProtocolDecoder` | 字节 → `DecodedPacket`（HCI 参数、L2CAP/ATT/SMP/RFCOMM/SDP 嵌套） | 无 |
| `ShallowDecoder` | 只解析索引所需字段，产出 `RecordFacts` 的协议部分 | 无（仅看单记录） |
| `AclStreamReassembler` | 按 (handle, direction) 聚合分片，产出完整 L2CAP PDU | 有（每次详情会话新建） |
| `ConnectionResolver` | 从事件流推导 `ConnectionEpoch` | 有（索引期间累积） |
| `QueryMatcher` | `RecordFacts` × `LogQuery` → bool | 无 |
| `CaptureSummarizer` | 汇总 `RecordFacts` → `CaptureStatistics` | 无 |
| `HexDumper` | 字节 → 16 字节/行文本 | 无 |
| `inspect_att`（GATT parser） | ATT PDU → opcode/ATT handle/值/UUID 列表 | 无 |
| `RecordPayloadFilter`（应用层） | payload 级 UUID/值/报文正则 + deep hex | 有（AttInspector 缓存） |

**为什么浅/深解码分开**：索引要处理百万条记录，不能为每条做跨分片重组与完整参数解析；
但用户搜索又需要「ATT Write」这类语义。折中：索引期只解析到足以分类/搜索的字段（HCI 头 +
首分片 L2CAP/ATT 头），详情/导出时再深解码。该决策记录于 ADR-0004。

## 领域事件

单机应用，不需要持久化事件总线；以下事件作为应用层通知（progress callback / UI 消息）存在：

| 事件 | 载荷 | 触发 |
|------|------|------|
| `CaptureOpened` | CaptureHeader, file size | 文件头解析成功 |
| `IndexingProgressed` | processed, total_estimate, elapsed | 每 N 条 |
| `CaptureIndexed` | CaptureStatistics | 索引完成 |
| `RecordsQueried` | LogQuery, matched_count, elapsed_ms | 查询完成 |
| `ExportProgressed` | written, total | 每 N 行 |
| `ExportCompleted` | path, rows, bytes | 导出完成 |
| `TaskFailed` | stage, message | 任一步骤异常 |

## 仓储与端口

领域/应用层只依赖接口（`typing.Protocol`，Python 3.9 可用）：

```python
class CaptureRepository(Protocol):
    def open(self, path: str, progress: ProgressSink) -> Capture: ...
    def read_payload(self, capture: Capture, index: int) -> bytes: ...
    def read_record_bytes(self, capture: Capture, index: int) -> bytes: ...

class CsvExportPort(Protocol):
    def export(self, rows: Iterable[ExportRow], path: str,
               columns: Sequence[str], progress: ProgressSink | None) -> ExportReport: ...
```

实现分别位于 `infrastructure/btsnoop/reader.py` 与 `infrastructure/export/csv_exporter.py`。

## 策略（Policy）

1. **时间戳归一化策略**：先按 btsnoop 规范（year-0 µs）解释，若结果早于 1970 或晚于
   2100，再尝试 Unix epoch；若原始值落在 `[1970, 2100]` 且 year-0 解释落在合理抓包年份，
   以「更接近文件 mtime」者为准。判定结果写入 `Timestamp.time_base`，UI 明示。（ADR-0005）
2. **摘要策略**：`<子类型名> <关键字段>`，长度上限 120 字符；未知类型输出
   `HCI <type> len=N`。摘要只依赖浅解码，保证索引速度。
3. **分类策略**：见 `ubiquitous-language.md` 的分类表；ACL 续片不重复归类。
4. **查询策略**：自由文本对摘要做大小写不敏感子串匹配；结构化键精确/范围匹配；
   所有条件 AND；空 `LogQuery` 匹配全部。（ADR-0006）
5. **导出策略**：导出使用与表格相同的 `LogQuery`，保证「所见即所得」；流式写，内存 O(1)。

## 明确不在领域层的东西

- tkinter 控件、事件循环、剪贴板。
- `mmap`、文件路径、CSV 方言、时区数据库。
- 进度条百分比（应用层只上报 `processed/total`，UI 决定如何展示）。
- 十六进制大小写等展示偏好（VO 提供规范形式，UI 可覆盖）。

这些边界保证领域模型可以被无 GUI 的单元测试完整覆盖。目录/zip 的合并由
`FolderCaptureRepository` 适配器实现同一 `CaptureRepository` 端口；G 级日志由
`DiskRecordIndexBuilder` 实现同一 `RecordIndexView`；领域层不感知文件数量或索引介质。
