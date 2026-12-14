# CSV 导出设计

## 语义

时间范围过滤（`--from/--to` 或 `since/until`）与其它查询条件一样作用于导出；
CSV 的 `time_utc` 为 UTC ISO，另可选 `time_local`/`time_rel_ms`。

导出永远基于一个**明确的记录集合**：

| 范围 | 来源 | 说明 |
|------|------|------|
| `ALL` | `0..record_count-1` | 忽略当前筛选 |
| `FILTERED` | 与表格相同的 `LogQuery` 的匹配结果 | 默认 |
| `SELECTED` | UI 多选索引 | 无选中时禁用 |

列集合由用户勾选，顺序固定（见下表），不随 UI 列顺序变化。

## 列定义

| key | 表头 | 取值 | 默认 |
|-----|------|------|------|
| `index` | `record` | 0-based 记录序号 | ✓ |
| `file` | `file` | 来源文件名（目录/zip 合并时必需） | ✓ |
| `time_utc` | `time_utc` | `YYYY-MM-DDTHH:MM:SS.mmmZ` | ✓ |
| `time_local` | `time_local` | `YYYY-MM-DD HH:MM:SS.mmm`（系统时区） |  |
| `time_rel_ms` | `time_rel_ms` | 相对首条记录，毫秒，3 位小数 |  |
| `direction` | `direction` | `TX` / `RX` | ✓ |
| `packet_type` | `packet_type` | `Command` / `Event` / `ACL` / `SCO` / `ISO` / `0xNN` | ✓ |
| `category` | `category` | 分类枚举名，如 `ACL_ATT` | ✓ |
| `subtype` | `subtype` | opcode/event/ATT 操作名；未知为空 | ✓ |
| `opcode` | `opcode` | `0x2006` 形式，仅 Command |  |
| `event_code` | `event_code` | `0x3e` 形式，仅 Event |  |
| `att_opcode` | `att_opcode` | `0x1b` 形式，仅 ATT |  |
| `handle` | `handle` | 连接 handle，`0x0040` 形式，无则空 | ✓ |
| `att_handle` | `att_handle` | ATT 属性 handle，`0x0014` 形式，无则空 | ✓ |
| `address` | `address` | `AA:BB:CC:DD:EE:FF`，未知为空 |  |
| `l2cap_cid` | `l2cap_cid` | `0x0004` 形式，无则空 |  |
| `gatt_uuid` | `gatt_uuid` | 解析到/学习到的 GATT UUID（特征 + service），`; ` 分隔；无则空 |  |
| `att_value_hex` | `att_value_hex` | ATT value 大写 hex；长写/长读会先重组 |  |
| `status` | `status` | 十进制状态码；无状态字段为空 | ✓ |
| `length` | `length` | `included_length` | ✓ |
| `orig_length` | `orig_length` | `original_length` |  |
| `truncated` | `truncated` | 1 = included<original（filtered 日志） |  |
| `drops` | `drops` | 累计丢包 |  |
| `summary` | `summary` | 与表格一致的摘要 | ✓ |
| `delta_prev_ms` | `delta_prev_ms` | 与上一条**导出结果**的时间差，3 位小数 |  |
| `delta_prev_group_ms` | `delta_prev_group_ms` | 与同组上一条的时间差 | ✓ |
| `delta_first_ms` | `delta_first_ms` | 与同组首条的时间差；首条为 0.000 |  |
| `occurrence` | `occurrence` | 同组序号，从 1 开始 |  |
| `raw_hex` | `raw_hex` | HCI 包类型字节之后的 payload，大写 hex 无空格 |  |

`raw_hex` 可能非常大（ACL 分片最大 ~64 KiB），默认关闭；导出对话框提示体积风险。
`gatt_uuid`/`att_value_hex` 需要逐行读取并按需做 ACL→L2CAP→ATT 重组，默认关闭。

### 时间差的“组”定义

时间差基于**导出/匹配结果**，不是全量报文：

```
组键 = (connection_epoch, att_handle, category, subtype)
```

因此：

- `handle:0x40 att_handle:0x0014` 导出的 `delta_prev_group_ms` 就是该 HID report
  value handle 相邻通知的间隔；
- `uuid:2a4d` 导出的 delta 是该特征相关报文之间的间隔；
- 同一 ATT handle 上的通知/读/写按 `subtype` 分开，避免把 HID 通知周期
  和读响应混在一起；`delta_prev_ms` 仍给出所有匹配结果的连续间隔。

`delta_prev_ms` 则是纯粹的上一条匹配结果间隔，适合看整体节奏。

## 行生成

```python
def iter_rows(session, indices, columns):
    first_ts = session.base_ns
    prev_ts = None
    groups = {}
    for i in indices:
        ts = timestamps_ns[i]
        info = att_inspector.inspect(i) if need_uuid_or_value else None
        # 更新 prev_ts / groups，计算 delta_prev / delta_group / delta_first
        yield [project(col, i, info, deltas) for col in columns]
```

- 标量列直接读列式索引；`gatt_uuid`/`att_value_hex` 用 `AttInspector` 取 ATT 信息，
  必要时重组 ACL 分片。
- `raw_hex` 直接从 mmap 切片转 hex，不复制整包到 list。
- 时间格式在导出开始时确定（UTC/本地），避免逐行查询 `astimezone()` 的 TZ 数据。
- `FILTERED` 且查询含 payload 条件（UUID 正则/值正则/报文正则/deep）时：
  若该查询正是当前结果，复用命中索引；否则在导出前用同一 `RecordPayloadFilter`
  重新筛选，保证“所见即所得”。

## 写出

```python
with open(path, 'w', encoding='utf-8', newline='') as f:
    writer = csv.writer(f, delimiter=',', quotechar='"', quoting=csv.QUOTE_MINIMAL)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
        if n % 5000 == 0:
            progress(n, total); check_cancel()
```

- `newline=''` 必须设置，否则 Windows 上会多空行。
- 默认 UTF-8 无 BOM；设置项提供「Excel 兼容（BOM）」。
- 取消：关闭文件后 `os.remove(path)`（若已存在同名文件，先写 `.part` 再原子替换，
  避免覆盖用户旧文件后取消导致数据丢失）。
- 目标路径已存在：覆盖前由 UI 确认；实现上用 `.part` + `os.replace`。

## 性能

- 100 万行、10 列的 CSV 约 150–250 MB，写入时间取决于磁盘；目标 ≥ 3 万行/s。
- 选择 `gatt_uuid`/`att_value_hex`/`raw_hex` 会显著增加耗时，按需勾选。
- 进度按行数上报，不按字节（字节数无法预知）。
- `csv.writer` 是 C 实现，转义开销可接受；不要在 Python 里手动拼字符串。

## 可测试性

- `CsvExporter` 接收 `Iterable[Sequence[str]]` + 表头，不依赖领域对象，便于单测。
- 用例层负责把 `LogQuery` → 索引集合 → 行迭代器；测试用合成 capture 验证：
  - 过滤语义与 `QueryRecords` 一致；
  - 含逗号/引号/换行的摘要正确转义；
  - 取消后不留下目标路径（或只留下旧文件）。
