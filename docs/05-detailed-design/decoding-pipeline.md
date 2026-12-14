# 解码管线

## 总览

```
mmap bytes
  │
  ├─ BtsnoopReader.iter_records()
  │     └─ RawRecord(index, data_offset, lengths, flags, drops, ts_us, first byte)
  │
  ├─ normalize_timestamp(raw_us) ──▶ Timestamp(raw, utc_ns, time_base, inferred)
  │
  ├─ infer_packet_type(datalink, raw)
  │     └─ H4: first byte; H1: flags; H4 missing byte: fallback
  │
  ├─ ShallowDecoder.analyze(packet_type, payload) ──▶ RecordFacts
  │     ├─ COMMAND: opcode/OGF/OCF/name, summary
  │     ├─ EVENT: code/name, Command Complete/Status, LE Meta, status/handle
  │     ├─ ACL: handle/PB/BC, L2CAP CID, ATT opcode + ATT handle + first UUID
  │     └─ SCO/ISO: handle/length (+ ISO seq/status)
  │
  ├─ ConnectionResolver.observe(index, packet_type, payload) ──▶ epoch_id
  │
  └─ RecordIndexBuilder.append(header, packet_type, facts, epoch_id)
        └─ arrays + TextPool + statistics
```

浅解码是**无跨记录状态**的，唯一例外是 `ShallowDecoder._psm_by_cid`：
从 L2CAP 信令请求/响应学习动态 CID → PSM，用于把后续 ACL 标为 SDP/RFCOMM。
该映射按捕获生命周期存在，不影响记录顺序或分页。

## 浅解码 vs 深解码

| 维度 | 浅解码（索引） | 深解码（详情/导出） |
|------|----------------|----------------------|
| 触发 | 打开文件，每条记录一次 | 选中记录/导出按需 |
| HCI 命令参数 | 只取 opcode/名字，少数常用参数进摘要 | 完整参数树 |
| 事件 | Command Complete/Status、LE Meta 关键字段 | 完整参数、广播报告逐条展开 |
| ACL 分片 | 只看单条，首片解析 L2CAP 头 | 跨记录重组（向前/向后 256 条窗口） |
| ATT | opcode + ATT handle + 首个 16-bit UUID + 少量值 | 每种 opcode 的字段 + UUID 列表 |
| SMP | opcode | 配对参数、密钥分发位 |
| L2CAP 信令 | code/PSM/CID 学习 | 每种 code 的字段 |
| 性能 | ~212k 条/s | 0.01 ms/条（普通） |
| 产物 | `RecordFacts` + summary | `DecodedPacket` + `LayerNode` 树 |

## 分类规则

| Packet type | 条件 | Category |
|-------------|------|----------|
| 0x01 | 任意 | `COMMAND` |
| 0x04 | event 0xFF | `VENDOR` |
| 0x04 | 其他 | `EVENT` |
| 0x02 | 首片 + CID 0x0004 | `ACL_ATT` |
| 0x02 | 首片 + CID 0x0006/0x0007 | `ACL_SMP` |
| 0x02 | 首片 + CID 0x0001/0x0005 | `ACL_L2CAP_SIGNALING` |
| 0x02 | 首片 + 动态 CID 且 PSM=0x0001 | `ACL_SDP` |
| 0x02 | 首片 + 动态 CID 且 PSM=0x0003 | `ACL_RFCOMM` |
| 0x02 | 首片 + 其他/未知 | `ACL_OTHER` |
| 0x02 | 续片 | `ACL_OTHER`（摘要标注 continuation） |
| 0x03 | 任意 | `SCO` |
| 0x05 | 任意 | `ISO` |
| 其他 | 任意 | `UNKNOWN` |

**续片不重复归类**：一个 ATT 长写跨 2 片时，只有首片计为 `ACL_ATT`，续片计
`ACL_OTHER`，避免统计翻倍。地址/epoch 仍然赋给续片（有 ACL handle）。

## 摘要策略

摘要目标：一行内让人判断“这条是否相关”，并承载可搜索字段。

| 类型 | 格式示例 |
|------|----------|
| Command | `LE Set Advertising Enable 0x200A enable=1` |
| Command Complete | `Command Complete LE Set Advertising Enable status=0x00` |
| Command Status | `Command Status LE Create Connection status=0x00` |
| Connection Complete | `Connection Complete status=0x00 handle=0x0040` |
| LE Connection Complete | `LE Meta LE Connection Complete status=0x00 handle=0x0040` |
| Advertising Report | `LE Meta LE Advertising Report reports=1` |
| Disconnection | `Disconnection Complete status=0x00 handle=0x0040 reason=0x13` |
| ATT | `ATT Write Command handle=0x0012 len=5`；发现响应带 `uuid=0x2A4D` |
| ATT Error | `ATT Error Response handle=0x00FF len=5 error=0x01` |
| SMP | `SMP Pairing Request len=7` |
| Signaling | `L2CAP Connection Request id=1 len=4 psm=RFCOMM` |
| ACL 其他 | `ACL cid=0x0042 psm=RFCOMM len=4` |
| 续片 | `ACL continuation handle=0x0040 len=20` |
| SCO | `SCO handle=0x0001 len=4` |
| ISO | `ISO handle=0x0002 seq=7 len=4` |

长度上限 140 字符；超出截断。摘要存入 `TextPool`（UTF-8 拼接 + offsets）。

### GATT UUID 提取（浅解码）

`inspect_att`（`domain/services/gatt_parser.py`）在索引期为每个 ATT 首分片提取：

- **单 handle 操作**：`att_handle` 直接取（通知/读/写/Error Response）。
- **发现响应**：
  - 特征声明值长度 5/19（properties + value_handle + UUID）→ UUID；
  - 包含声明值长度 6/20（handle + end + UUID）→ UUID；
  - Read By Type/Group Type 的直接 UUID 字段；
  - Find Information Response 的 handle+UUID 对；
  - Read By Type Response 的 2/16 字节值按 UUID 处理。
- 多 entry 响应取**第一个** handle 与**第一个** 16-bit UUID 存入索引；
  更多 UUID 在 payload 过滤/详情中展示。

启发式无法识别的厂商格式不会中断解析：`att_handle`/`uuid16` 为 -1，
仍可通过 `value:`/`regex:` 的 payload 路径匹配。

### 状态提取

| 来源 | status |
|------|--------|
| Command Complete | `return_params[0]`（无返回参数则 -1） |
| Command Status | `params[0]` |
| Connection/Disconnection/Encryption/LE Meta 关键子事件 | 首字节 |
| ATT Error Response | error code（用于“仅错误”筛选） |
| SMP Pairing Failed | reason code（同上） |
| 其他 | -1（不猜测） |

注意：status 列混合了 HCI status 与 ATT/SMP 错误码；UI 的“仅错误”语义是
“非零”，详情里给出具体名称。

## ACL 重组（详情）

`AclStreamReassembler` 按 `(handle, direction)` 维护一个 pending buffer：

1. PB=0/2（首片）：丢弃旧 pending，新 buffer = 当前 L2CAP 字节；记录 start_index。
2. PB=1（续片）：追加；若没有 pending 则忽略。
3. 缓冲 ≥4 字节后读 L2CAP `length`，总长 = 4 + length；达到总长即完整。
4. 超过 65539 字节（L2CAP 最大）丢弃并报 `ReassemblyError`。

详情用例 `GetRecordDetail`：

- 若选中首片：从该条向后扫描同 handle/方向，喂给 reassembler，最多 256 条。
- 若选中续片：先向前最多 256 条找到同 handle/方向的最近首片，再向后重组。
- 同 handle 的其他首片出现表示前一 PDU 不完整，停止。
- 不完整时：只解码首片可见部分，notes 标注 `incomplete L2CAP reassembly` /
  `continuation fragment without a complete PDU`。
- 完整时把 `(declared_length, cid) + payload` 作为 `l2cap_bytes` 传给深解码，
  并记录 fragment_start/end；UI 显示 `#a..#b (n fragments)`。

> 重组窗口 256 条是工程折中：L2CAP 最大 64 KiB，按 27 字节/片约 2400 片；256 条
> 覆盖绝大多数真实 ATT/SDP 交互，又避免详情点击触发全文件扫描。

## 连接 epoch

`ConnectionResolver.observe`：

| 事件 | 动作 |
|------|------|
| BR/EDR Connection Complete (0x03) | status=0 → 新建 epoch(handle, bdaddr, role=unknown) |
| LE Connection Complete (0x3E/0x01, 0x0A, 0x29) | status=0 → 新建 epoch，role=central/peripheral |
| Disconnection Complete (0x05) | status=0 → 关闭 epoch，end_index=当前记录（含） |
| 其他 | 无 |

- 同一 handle 在新 Connection Complete 到来时，先把旧 epoch 关闭在 `index-1`。
- `observe` 返回当前记录应归属的 epoch：连接事件返回新 epoch，断开事件返回旧 epoch，
  其余返回 None（由 repository 用 handle 查 active 表）。
- 命令等无 handle 的记录 epoch_id=-1，不参与地址筛选（语义正确）。
- `Capture.connections` 保留 open epoch（end_index=-1），UI 显示 `open`。

## ISO

浅解码只取 handle、seq、SDU 长度、status；深解码展开 timestamp/PB/status。
ISO 分片重组不在 v1 范围（CIS/BIS 与 ACL 是不同 handle 空间）。

## 厂商数据

- OGF 0x3F 命令：仍归 `COMMAND`，摘要带厂商名称（若在表中）。
- 事件 0xFF：`VENDOR`，详情显示原始 hex；0xFE 为 Reserved。
- 未知包类型：`UNKNOWN` + 原始 hex，不中断。

## 失败与容错

| 情况 | 行为 |
|------|------|
| 记录头不足 24 字节 | 停止，`truncated=True`，skipped+1 |
| `incl_len=0` | 跳过，skipped+1 |
| `incl_len` 越过 EOF 或 >1 MiB | 停止，skipped+1 |
| 记录内 HCI 长度字段与 `incl_len` 不符 | 按实际字节解码，摘要显示实际长度 |
| 未知 opcode/event/opcode | 名称回退为 hex |
| 重组的 L2CAP 长度非法 | 丢弃 buffer，详情标注不完整 |
| btsnooz zlib 损坏 | 不自动转换，按普通文件报格式错误 |

## 单测对应

- `test_decoder.py`：PB 语义、ATT 错误线序、SMP、信令 CID→PSM、ISO、重组。
- `test_index.py`：facts/header/统计。
- `test_end_to_end.py`：长写跨片重组、H1。
- `test_reader.py`：截断、拼接头、H1 推断。
