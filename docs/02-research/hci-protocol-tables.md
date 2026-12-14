# HCI / L2CAP / ATT / SMP 解码表与结构

> 代码中的权威表：`hci_analyzer/domain/services/tables.py`（名称与码值）、
> `domain/services/decoder.py`（字段布局）。本文记录约定、关键结构与调研纠正，
> 不重复粘贴全部 300+ 条 opcode。

## 1. 字节序约定

| 层 | 字节序 |
|----|--------|
| btsnoop 文件头/记录头 | 大端 |
| HCI 命令/事件/ACL/SCO/ISO | 小端 |
| L2CAP / ATT / SMP / RFCOMM | 小端 |
| SDP | 大端（BER/DE） |
| BD_ADDR | 6 字节，HCI 传输为 LSB-first；显示时反转 |

`opcode = (OGF << 10) | OCF`；线路上 16 位小端。

## 2. HCI 包布局（类型字节之后）

```
Command : opcode:u16, plen:u8, params[plen]
Event   : event_code:u8, plen:u8, params[plen]
ACL     : handle_flags:u16, dlen:u16, data[dlen]
SCO     : handle_flags:u16, dlen:u8, data[dlen]
ISO     : handle_flags:u16, data_total_length:u16, [timestamp:u32],
          [seq:u16, sdu_len_status:u16], data
```

## 3. OGF

| OGF | 名称 |
|-----|------|
| 0x00 | No Operation |
| 0x01 | Link Control |
| 0x02 | Link Policy |
| 0x03 | Host Controller & Baseband |
| 0x04 | Informational Parameters |
| 0x05 | Status Parameters |
| 0x06 | Testing |
| 0x08 | LE Controller |
| 0x3E | Reserved / Logo Testing |
| 0x3F | Vendor-Specific |

> 常见错误：把 LE 记为 OGF 7。实际 `0x2000 >> 10 == 8`。

## 4. 命令表

`tables.COMMANDS` 覆盖：
- BR/EDR Link Control / Link Policy / Controller & Baseband / Informational /
  Status / Testing 的常用命令；
- AOSP Android 14 使用的 LE 命令 **0x2001–0x207E 全量**；
- AOSP 已知 Android 厂商 opcode（0xFC1E、0xFD30、0xFD53…）。

值得注意的修正（相对网上常见旧表）：
- `0x0415 Change Connection Link Key`，`0x0417 Link Key Selection`。
- `0x0807 QoS Setup`，`0x0809 Role Discovery`，`0x080B Switch Role`。
- Controller & Baseband：`0x0C11 Write Stored Link Key`、`0x0C12 Delete`、
  `0x0C13 Write Local Name`、`0x0C14 Read Local Name`。
- `0x0C31 Set Controller To Host Flow Control`、`0x0C33 Host Buffer Size`、
  `0x0C35 Host Number Of Completed Packets`。
- `0x0C52 Write Extended Inquiry Response`、`0x0C53 Refresh Encryption Key`。
- LE：`0x204C Read RF Path Compensation`、`0x204E Set Privacy Mode`、
  `0x2060 Read Buffer Size v2`、`0x2061 Read ISO TX Sync`、`0x2062 Set CIG Parameters`…
  （0x204C 之后整体与旧表不同，以 AOSP/Core 5.4 为准）。

未知 opcode 回退为 `OGF 名称 / OCF 0xNNN`，搜索仍可用 `opcode:0x....`。

## 5. 事件与 LE Meta

- `tables.EVENTS` 覆盖 Core 5.4 常用事件（0x01–0x59）+ 0xFF Vendor-Specific。
- `0xFE` 不是标准厂商事件，标为 Reserved / Logo Testing。
- `0x3E` 为 LE Meta，子事件见 `tables.LE_SUBEVENTS`（0x01–0x38）。

关键布局：

```python
# Connection Complete (0x03)
status:u8, handle:u16, bdaddr:6s, link_type:u8, encr_enabled:u8

# Disconnection Complete (0x05)
status:u8, handle:u16, reason:u8

# Command Complete (0x0E)
num_cmd_pkts:u8, opcode:u16, return_params   # return_params[0] = status

# Command Status (0x0F)
status:u8, num_cmd_pkts:u8, opcode:u16       # status 0 = PENDING
```

Command Status 的 0 表示“命令已接受、稍后完成”，不是成功；UI 只在文本上呈现，
不与 Command Complete 的 0 混淆。

常见 Command Complete 返回参数（去掉 status 后）由
`tables.COMMAND_COMPLETE_RETURNS` 解码，例如：

| opcode | 返回 |
|--------|------|
| 0x1001 | hci_version, hci_revision, lmp_version, manufacturer, lmp_subversion |
| 0x1005 | acl_mtu, sco_mtu, acl_max_pkt, sco_max_pkt |
| 0x1009 | bd_addr（LSB-first，显示反转） |
| 0x2002 | le_acl_mtu, le_acl_max_pkt |
| 0x2060 | le_acl_mtu, le_acl_max_pkt, iso_mtu, iso_max_pkt |
| 0x202F | max_tx_octets, max_tx_time, max_rx_octets, max_rx_time |

### LE 事件（本项目用于连接关联）

| 子事件 | 用途 |
|--------|------|
| 0x01 LE Connection Complete | handle ↔ address、role |
| 0x0A / 0x29 Enhanced Connection Complete | 同上（v1/v2） |
| 0x02 Advertising Report | 广播地址/RSSI/AD 数据 |
| 0x0D Extended Advertising Report | 仅基础展示（不展开每条 report） |
| 0x03 / 0x04 / 0x0C | status + handle |

## 6. ACL / SCO

```
ACL word: handle[11:0], pb[13:12], bc[15:14]
SCO word: handle[11:0], packet_status[13:12], reserved[15:14]
```

**ACL PB（Core 5.4）**

| PB | 含义 |
|----|------|
| 0b00 | 首片，非自动可刷 |
| 0b01 | 续片 |
| 0b10 | 首片，自动可刷 |
| 0b11 | 保留 |

这是最容易写错的一处：旧资料常写 “0/2 首片、1 续片” 是对的，但把 3 当首片是错的。
本项目早期实现也曾把 0 当续片，导致真实 H1 日志全部误判；已由单测固定。

**BC**：0 点对点，1 广播，2/3 保留。

## 7. ISO（LE Audio）

Core 5.4 Vol 4 Part E 5.4.5：

```
w0: handle[11:0], pb[13:12], ts[14]
w1: data_total_length[13:0]
if ts: timestamp:u32
if pb in (0, 2):
    packet_sequence_number:u16
    w2: iso_sdu_length[11:0], rfu[13:12], status[15:14]
payload
```

- PB：0 首片、1 中间片、2 完整 SDU、3 末片（与 ACL 不同）。
- `data_total_length` 是本 HCI 包的片段长度；`ISO_SDU_Length` 是整个 SDU 长度。
- 只有 controller→host 的 `Packet_Status` 有效。
- CIS/BIS handle 不是 ACL handle，需通过 LE CIS Established / BIG Sync Established 关联
  （v1 仅展示，不做音频流重组）。

## 8. L2CAP

```
length:u16, cid:u16, payload[length]
```

### 固定 CID

| CID | 含义 |
|-----|------|
| 0x0001 | BR/EDR signaling |
| 0x0002 | Connectionless |
| 0x0003 | Previously used（历史 AMP Manager） |
| 0x0004 | ATT（LE-U；BR/EDR 上 GATT 走 PSM 0x001F） |
| 0x0005 | LE signaling |
| 0x0006 | SMP（LE-U） |
| 0x0007 | SMP（BR/EDR） |
| 0x003F | Previously used（历史 AMP Test Manager） |

动态 CID：ACL-U 0x0040–0xFFFF；LE-U 0x0040–0x007F。

### Signaling（CID 0x0001/0x0005）

```
code:u8, identifier:u8, length:u16, data[length]
```

`tables.L2CAP_SIGNALING` 覆盖 0x01–0x1A。关键布局：

| code | data |
|------|------|
| 0x01 Command Reject | reason:u16, data |
| 0x02 Connection Request | psm:u16, scid:u16 |
| 0x03 Connection Response | dcid:u16, scid:u16, result:u16, status:u16 |
| 0x04 Configure Request | dcid:u16, flags:u16, options |
| 0x05 Configure Response | scid:u16, flags:u16, result:u16, options |
| 0x06/07 Disconnect | dcid:u16, scid:u16 |
| 0x12 Conn Param Update Req | interval_min, interval_max, latency, timeout |
| 0x14 LE CB Conn Req | le_psm:u16, scid:u16, mtu:u16, mps:u16, credits:u16 |
| 0x15 LE CB Conn Rsp | dcid:u16, mtu:u16, mps:u16, credits:u16, result:u16 |
| 0x16 LE Flow Control Credit | cid:u16, credits:u16 |
| 0x17 CB Conn Req | spsm:u16, mtu:u16, mps:u16, credits:u16, scid:u16 |
| 0x18 CB Conn Rsp | mtu:u16, mps:u16, credits:u16, result:u16, dcid:u16 |

> 注意：0x17 的 SCID 在偏移 8，0x18 的 DCID 在偏移 8。本项目用此建立
> CID→PSM 映射，从而把动态 CID 分类为 SDP/RFCOMM。信令学到的映射只用于分类，
> 不做完整信令状态机。

PSM：0x0001 SDP、0x0003 RFCOMM、0x001F ATT(BR/EDR)、0x0027 EATT。

## 9. ATT

`tables.ATT_OPCODES` 覆盖 0x01–0x23、0x52、0xD2。

**Error Response 的正确线序**（容易写错）：

```
opcode=0x01, request_opcode:u8, handle:u16, error_code:u8
```

不是 `error, handle`。本项目早期实现曾把 request_opcode 当 handle 的低字节，
已由 `test_att_error_response_handle_order` 固定。

主要布局：

```
0x02/0x03 MTU: mtu:u16
0x04 Find Info Req: start:u16, end:u16
0x08 Read By Type Req: start:u16, end:u16, type:u16
0x0A Read Req: handle:u16
0x0C Read Blob Req: handle:u16, offset:u16
0x12/0x52 Write: handle:u16, value
0x16 Prepare Write: handle:u16, offset:u16, value
0x18 Execute Write: flags:u8
0x1B/0x1D Notify/Indicate: handle:u16, value
0xD2 Signed Write: handle:u16, value, signature:12s
```

默认 MTU 23，通知值通常 ≤20 字节；长写/长读会跨 ACL 分片，详情视图负责重组。

## 10. SMP（CID 0x0006 / 0x0007）

`tables.SMP_OPCODES` 覆盖 0x01–0x0E。

```
Pairing Request/Response: io_cap:u8, oob:u8, authreq:u8 M
                          max_key_size:u8, init_key_dist:u8, resp_key_dist:u8
Pairing Failed: reason:u8
Security Request: authreq:u8
Identity Address Information: addr_type:u8, bdaddr:6s
Public Key: x:32s, y:32s
DHKey Check: 16s
```

authreq 位：0x01 Bonding、0x04 MITM、0x08 Secure Connections、0x10 Keypress、0x20 CT2。

## 11. SDP / RFCOMM（v1 只做分类与基础展示）

- SDP：PSM 0x0001，大端；PDU 头 `pdu_id:u8, tid:u16, len:u16`；DE 头
  `(type<<3)|size_index`。完整 BER 解析不在 v1 范围，详情显示 raw payload。
- RFCOMM：PSM 0x0003；帧 `address:u8, control:u8, length:u8|u16, info, fcs:u8`。
  UIH + DLCI 0 的 MCC 可识别 PN 等；v1 只显示 L2CAP raw。
- 分类：索引期通过 L2CAP 信令的 PSM 把动态 CID 标为 `ACL_SDP` / `ACL_RFCOMM`；
  无法确定时为 `ACL_OTHER`。

## 12. 与实现的映射

| 协议知识 | 代码 |
|----------|------|
| opcode/event/ATT/SMP 名称 | `domain/services/tables.py` |
| 浅解码（索引） | `domain/services/decoder.py: ShallowDecoder` |
| 深解码（详情） | `domain/services/decoder.py: ProtocolDecoder` |
| ACL 重组 | `AclStreamReassembler` |
| 连接 epoch | `domain/services/connections.py` |
| CID→PSM 学习 | `ShallowDecoder._learn_signaling` |
| ISO 头 | `decoder.parse_iso_header` |

## 13. 来源

- Bluetooth Core 5.4 Vol 4 Part E（HCI）、Vol 3 Part A（L2CAP）、Part F（ATT）、
  Part H（SMP）：
  https://www.bluetooth.com/specifications/specs/core-specification-5-4/
- AOSP `hci_packets.pdl`（Android 14）：
  https://android.googlesource.com/platform/packages/modules/Bluetooth/+/refs/tags/android-14.0.0_r1/system/gd/hci/hci_packets.pdl
- AOSP `l2cap_packets.pdl` / `smp_packets.pdl`（同上 tag）
- Wireshark dissectors：
  `packet-bthci_cmd.c`、`packet-bthci_evt.c`、`packet-bthci_acl.c`、
  `packet-bthci_iso.c`、`packet-btl2cap.c`、`packet-btatt.c`、`packet-btsmp.c`
- BlueZ `lib/bluetooth/hci.h`、`l2cap.h`
- RFCOMM 1.2 / SDP 规范（Bluetooth SIG）
