# 索引与查询设计

## 目标

| 指标 | 目标（100 万条记录，M 系列 Mac） |
|------|-----------------------------------|
| 打开 + 建索引 | ≤ 15 s（浅解码） |
| 索引内存 | ≤ 250 MB |
| 结构化/摘要查询 | ≤ 1 s |
| 翻页渲染 | ≤ 100 ms/页（1000 行） |
| 详情解码 | ≤ 200 ms/条（普通长度） |
| CSV 导出 | ≥ 3 万行/s（不含 raw hex） |

以上为目标值，实测结果回填 `performance.md`。

## 列式索引

`RecordIndex` 不使用 `list[RecordFacts]`（每对象 ~200+ 字节，百万条 > 200 MB），
而是每个字段一条 `array`：

| 数组 | 类型 | 内容 | 估算/百万条 |
|------|------|------|-------------|
| `offset` | `array('Q')` | 记录数据在文件中的绝对偏移 | 8 MB |
| `ts_ns` | `array('Q')` | 归一化 UTC 纳秒 | 8 MB |
| `orig_len` | `array('I')` | 原始长度 | 4 MB |
| `incl_len` | `array('I')` | 实际长度 | 4 MB |
| `flags` | `array('I')` | btsnoop flags（方向/kind） | 4 MB |
| `pkt_type` | `array('B')` | HCI 包类型字节 | 1 MB |
| `category` | `array('B')` | `PacketCategory` 枚举值 | 1 MB |
| `subtype` | `array('i')` | opcode / event code / ATT opcode 等 | 4 MB |
| `status` | `array('h')` | 状态码，-1 = 无 | 2 MB |
| `handle` | `array('h')` | HCI 连接 handle，-1 = 无 | 2 MB |
| `att_handles` | `array('i')` | ATT 属性 handle，-1 = 无 | 4 MB |
| `uuid16s` | `array('i')` | 特征/直接 16-bit GATT UUID，-1 = 无 | 4 MB |
| `service_uuid16s` | `array('i')` | 所属 service 的 16-bit UUID，-1 = 无 | 4 MB |
| `cid` | `array('i')` | L2CAP CID，-1 = 无 | 4 MB |
| `drops` | `array('I')` | 累计丢包 | 4 MB |
| `time_base` | `array('B')` | 时间戳约定（year-0/Unix） | 1 MB |
| `summary_pool` | `bytearray` | 所有摘要的 UTF-8 拼接 | ~30 MB |
| `summary_off` | `array('Q')` | 每条摘要的起始偏移（末尾多一个哨兵） | 8 MB |
| 记录偏移（repository 私有） | `array('Q')` | mmap 随机读取 | 8 MB |

合计约 110 MB 量级，优于对象列表；1M 条实测峰值见 `performance.md`。

### G 级：磁盘列索引

文件/目录总大小 ≥200 MB（`HCI_DISK_THRESHOLD_MB`）时，`DiskRecordIndexBuilder`
按 100k 条块把 17 个列写入临时文件，摘要池按 1 MB 块写；`MmapRecordIndex` 用
`mmap + memoryview.cast` 暴露与内存索引相同的 `Sequence` 接口。查询/导出代码不变；
关闭时释放 view 并删除临时目录。`HCI_INDEX_MODE=memory|disk|auto` 可强制。

摘要池存**原始大小写**（表格直接展示规范名称）。大小写不敏感搜索不在 Python 里逐条
`lower()`（会为每条摘要分配临时 bytes），而是用 `re` 的 bytes 模式对整个池做 C 级扫描：

```python
pattern = re.compile(re.escape(needle.encode('utf-8')), re.IGNORECASE)
for m in pattern.finditer(pool_buf):
    record_index = offsets.bisect_right(m.start()) - 1
```

`re.IGNORECASE` 对 bytes 只做 ASCII 大小写折叠；HCI 摘要（命令/事件/地址/hex）均为 ASCII，
足够。若 needle 含非 ASCII，退化为分块 `.lower()` 扫描（少见，可接受）。
该决策记录于 ADR-0006。

## 文本池

```python
class TextPool:
    def __init__(self):
        self._buf = bytearray()
        self._offsets = array('Q', [0])
    def append(self, s: str) -> None:
        self._buf += s.encode('utf-8')
        self._offsets.append(len(self._buf))
    # freeze() 返回 bytearray，避免峰值时再复制一份
    def get(self, i: int) -> str:
        return self._buf[self._offsets[i]:self._offsets[i+1]].decode('utf-8')
    def find(self, needle: bytes) -> Iterable[int]:
        # 返回包含 needle 的摘要序号；实现为分块扫描 + offsets 二分
```

`find` 不需要逐条 `get()`：在 `_buf` 上 `find` 循环，命中位置用 `bisect` 在
`_offsets` 上定位记录号。这样一次 C 级 `bytes.find` 扫完整池，百万条摘要 < 100 ms。

## 查询模型

```python
@dataclass(frozen=True)
class LogQuery:
    text: str = ""
    categories: frozenset = frozenset()
    direction: Optional[Direction] = None
    handle: Optional[int] = None           # HCI connection handle
    att_handle: Optional[int] = None       # ATT attribute handle (min)
    att_handle_max: Optional[int] = None   # range max (== min for exact)
    address: Optional[AddressFilter] = None
    epoch_id: Optional[int] = None
    gatt_uuid: Optional[GattUuidFilter] = None
    value_regex: Optional[RegexFilter] = None
    packet_regex: Optional[RegexFilter] = None
    status: Optional[StatusPredicate] = None   # eq / ne / nonzero
    time_range: Optional[TimeRange] = None     # per-bound relative/absolute
    truncated: Optional[bool] = None           # included < original
    deep: bool = False
```

### 语法（搜索框）

| 形式 | 含义 | 示例 |
|------|------|------|
| 裸词 | 摘要/名称/地址子串，大小写不敏感 | `att write` |
| `cat:<name>` | 类别，逗号分隔为 OR | `cat:att,smp` |
| `dir:tx` / `dir:rx` | 方向 | `dir:tx` |
| `handle:0x40` / `handle:64` | 精确连接 handle | `handle:0x0040` |
| `att_opcode:0x1b` | ATT 操作码（别名 `att:`/`ao:`） | `att_opcode:0x1b` |
| `att_handle:0x14` | ATT 属性 handle | `att_handle:0x0014` |
| `att_handle:0x10-0x1f` | ATT handle 范围 | `att_handle:0x0010-0x001f` |
| `uuid:2a4d` | GATT UUID 精确（16/32/128-bit） | `uuid:2a4d` |
| `uuid:/2a4/` | UUID 正则（短/全 hex/canonical） | `uuid:/1812/` |
| `value:/temp=3\d/` | ATT value 正则 | `value:/^01/` |
| `regex:/1B12/` | 整条报文（摘要+payload hex/ASCII）正则 | `regex:/1B12/` |
| `addr:AA:BB:...` | 地址前缀/全量（大小写不敏感） | `addr:aa:bb:` |
| `opcode:0x2006` | HCI command opcode | `opcode:0x2006` |
| `event:0x3e` | HCI event code | `event:0x3e` |
| `sub:0x02` | ATT/SMP 等子类型码 | `sub:0x1b` |
| `cid:0x0004` | L2CAP CID | `cid:4` |
| `status:0` / `status!=0` | 状态 | `status!=0` |
| `t:1.234-2.000` | 相对首条记录的秒区间 | `t:1.2-3.4` |
| `since:+1.5s` / `until:2s` | 单端相对时间（ms/s/m/h） | `since:+1500ms` |
| `since:@1700000000` | 单端绝对 Unix 秒 | `until:@1700000010` |
| `since:2026-12-15T10:00:00Z` | 单端绝对 ISO（naive 按 UTC） | `from:... to:...` |
| `truncated:true` | 只看截断记录（included<original） | `trunc:false` |
| `len:>100` | 长度比较 | `len:>=64` |
| `"..."` | 含空格的裸词 | `"write request"` |

规则：
- 多个 token 之间 AND；同一 token 内逗号 OR。
- 未知键 → `QuerySyntaxError`，UI 在搜索框下方提示，不执行查询。
- 裸词中的数字/hex 不做特殊解释，避免误伤。
- `deep:on` 或 UI 复选框开启深度搜索；深度扫描 raw payload 的 hex（小写无空格）。
- `uuid:`/`value:` 隐含只匹配 ATT 记录；正则字面量 `/pattern/ims` 支持 i/m/s。
- UI 的高级筛选行（ATT Handle / GATT UUID / 值正则 / 报文正则）与这些 token 等价。

### 匹配顺序（性能）

1. 先用数组条件（category/direction/连接 handle/ATT handle/16-bit UUID/status/
   time/length）过滤出候选索引；`array` 上的 Python 循环 100 万条约 40–60 ms。
2. 有文本条件时，在候选集上做摘要匹配；若候选集为空则跳过文本扫描。
3. 无结构化条件、只有文本时，用摘要池正则得到命中记录集合，再与数组条件求交。
4. payload 级条件（UUID 正则/128-bit UUID、值正则、报文正则、deep hex）在第二遍
   由 `RecordPayloadFilter` 检查：读取 payload，必要时做 ACL→L2CAP→ATT 重组；
   每 3.2 万条检查取消并上报进度。
5. 空查询且按记录号升序直接返回 `range(n)`（不物化命中数组）；导出 `ALL` 同样迭代 range。
6. 索引 `timestamps_monotonic` 时，时间范围先 bisect 成 `[lo,hi)` 候选区间；
   文本命中数组也用 bisect 裁剪。
7. 摘要池 >8 MB 时按 8 MB 块 + 重叠扫描，每块检查取消（避免卡在单次 C 正则）。

结果以 `array('I')`（≤ 42 亿条足够）保存；分页切片 `indices[start:start+size]`。

## 排序

- 默认按记录序号升序。
- 可选按时间、长度、状态排序：对命中索引做 `sorted(key=...)`，100 万条约 0.5–1 s；
  在 worker 中执行，结果缓存到下次查询。
- 不提供多列排序（v1）。

## payload 级过滤的边界

- `value_regex` 的搜索文本是：ATT value 的小写 hex、大写 hex、带空格大写 hex、
  可打印 ASCII，以 `|` 分隔；因此既能写 `/0102/` 也能写 `/temp=3\d/`。
- `packet_regex` 的搜索文本是：摘要 + payload 小写 hex + 大写 hex + ASCII。
- `uuid` 正则对 UUID 的短形式（`2a4d`）、32 位全 hex、canonical dashed 形式匹配。
- 精确 16-bit UUID（含完整 Base UUID 写法）走 `uuid16s` 索引；正则/128-bit 走 payload。
- 索引保存“直接 UUID + 学到的特征 value handle UUID + service 范围 UUID”；
  一个发现响应含多个不同 UUID 时，后续 UUID 需用 `uuid:/regex/`。
- 映射按记录顺序学习；发现之前的报文不会回填。
- 正则由用户负责避免灾难性回溯；v1 不设超时，但可取消。

## 为什么不用 SQLite FTS

标准库自带 `sqlite3`，FTS5 通常也可用，但：
- 需要落盘临时库、处理并发与清理，增加失败面；
- 我们的“全文”只是百万级短摘要，`bytes.find` 足够快；
- 结构化字段用 `array` 比 SQL 更省内存、零查询解析开销。
保留将来切换为 SQLite 的可能：`RecordIndex` 是端口背后的实现，查询用例不感知。
