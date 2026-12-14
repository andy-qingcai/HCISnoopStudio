# btsnoop / Android HCI 日志格式调研

> 状态：已核实并用于实现。所有常量均在代码中有对应测试。
> 主要来源：Symbian btsnoop 规范（Wireshark 链接的 `btmodified_rfc1761.txt`）、
> Wireshark `wiretap/btsnoop.c`、AOSP `btsnoop.cc` / `snoop_logger*.{h,cc}`、
> AOSP `btsnooz.py`。

## 1. 文件头（16 字节，大端）

| 偏移 | 大小 | 字段 | 说明 |
|------|------|------|------|
| 0 | 8 | magic | `b"btsnoop\0"` |
| 8 | 4 | version | 规范为 `1`；其他值给出警告但按 v1 尝试 |
| 12 | 4 | datalink | Android 固定 `1002`（0x000003EA） |

```python
magic, version, datalink = struct.unpack_from(">8sII", data, 0)
```

## 2. 记录头（24 字节，大端）

| 偏移 | 大小 | 字段 | 说明 |
|------|------|------|------|
| +0 | 4 | original_length | 抓包时的完整 HCI 包长度，**含 H4 类型字节** |
| +4 | 4 | included_length | 文件中实际保存的长度，**含类型字节**；小于原始长度表示截断 |
| +8 | 4 | flags | 方向/命令事件位，见下 |
| +12 | 4 | cumulative_drops | Android 恒为 0，不能据此判断真实丢包 |
| +16 | 8 | timestamp | 有符号 64 位；规范为“year 0 起的微秒” |
| +24 | `included_length` | data | H4 时第 1 字节为 HCI 包类型，其后为 HCI 数据 |

关键点：
- **前进按 `incl_len`，不是 `orig_len`**。
- `orig_len > incl_len` = 抓包侧截断（filtered 模式常见）。
- 记录头 24 字节与 H4 类型字节是分开的；`included_length` 包含类型字节。

## 3. flags

| 值 | bit1 | bit0 | 含义 |
|----|------|------|------|
| 0 | 0 | 0 | ACL/SCO/ISO 数据，host → controller |
| 1 | 0 | 1 | ACL/SCO/ISO 数据，controller → host |
| 2 | 1 | 0 | HCI Command |
| 3 | 1 | 1 | HCI Event |

bit0 = 方向（0 发送，1 接收），bit1 = 命令/事件 vs 数据。
H4 记录以类型字节为准；H1（1001）没有类型字节，只能靠 flags 推断。

## 4. Datalink 类型

| 值 | 含义 | 本工具 |
|----|------|--------|
| 1001 | HCI H1（未封装，无类型字节） | 支持（靠 flags 推断包类型） |
| 1002 | HCI H4（UART，带 1 字节类型） | **Android 默认，完整支持** |
| 1003 | BCSP | 拒绝（明确报错） |
| 1004 | H5 | 拒绝 |
| 2001 | Linux Monitor（btmon） | 拒绝（flags 语义不同） |
| 2002 | BlueZ 5 Simulator | 拒绝 |

> 纠正一个常见误记：不存在 “1001=H4 / 1002=USB” 的官方定义。Wireshark 与规范
> 一致：1001=H1，1002=H4。

### HCI 包类型字节（1002）

| 字节 | 含义 |
|------|------|
| 0x01 | Command |
| 0x02 | ACL Data |
| 0x03 | SCO Data（含 eSCO） |
| 0x04 | Event |
| 0x05 | ISO Data（Core 5.2+，LE Audio） |
| 0xF0 / 0xF1 / 0xFF | Linux DIAG / DRV / Vendor（保留原值，标 Unknown） |
| 其他 | 保留；不中断解析，标 Unknown |

## 5. 时间戳

### 规范与生态

- 规范：64 位有符号整数，**year 0（0000-01-01 nominal Gregorian）起的微秒**。
- Android：`clock_gettime(CLOCK_REALTIME)` 得到 Unix 微秒后，**加上**
  `BTSNOOP_EPOCH_DELTA = 0x00DCDDB30F2F8000` 再写入。
- Wireshark 读取时**减去**同一常量：
  ```c
  static const int64_t KUnixTimeBase = INT64_C(0x00dcddb30f2f8000);
  ts -= KUnixTimeBase;
  ```
- 常量的十进制：`62,168,256,000,000,000` µs。
- 规范给出的 2000-01-01 锚点：`0x00E03AB44A676000`。

### 有趣的事实：12 天偏差

按朴素 proleptic Gregorian 计算，0000-01-01 到 1970-01-01 是 719,528 天
= 62,167,219,200,000,000 µs；而生态常量对应 719,540 天，多 12 天。
由于 **Android 写入与 Wireshark 读取使用同一常量**，显示仍然正确。
本工具以互操作性为准，使用同一常量（`timestamp.py`）。

### 归一化策略（实现）

```python
if raw_us <= 0:                # 早期启动 RTC 未设置
    Unix epoch, inferred=True
elif raw_us >= OFFSET:         # 2026 年 year-0 约 6.39e16
    unix_us = raw_us - OFFSET  # year-0 约定
else:                          # 第三方工具写 Unix µs
    unix_us = raw_us
```

两种约定在现代抓包中相差约 60 倍量级，不存在歧义。判定结果写入
`Timestamp.time_base`，状态栏明示；`raw_us == 0` 或结果超出 2000–2100 时标记
`inferred=True`。Wireshark 对 Unix-µs 日志会无条件减常量，显示成荒谬的 1970 前日期；
本工具不会。

## 6. btsnooz（legacy，bugreport 压缩块）

Android 6–12 的 bugreport 里可能出现：

```
--- BEGIN:BTSNOOP_LOG_SUMMARY
<base64>
--- END:BTSNOOP_LOG_SUMMARY
```

base64 解码后：

```
9 字节未压缩头（native little-endian）
  uint8  version            1 或 2
  uint64 last_timestamp     Unix 微秒（字段名 *_ms 是历史误名）
zlib 压缩流
  v1: uint16 length, uint32 delta, int8 type          (7 字节头)
  v2: uint16 length, uint16 packet_length, uint32 delta, int8 type (9 字节头)
      length-1 字节 HCI 数据（不含 H4 类型字节）
```

- `length` 含 1 字节 H4 类型；`packet_length` 是原始长度（v2 才有截断信息）。
- 类型字节是内部枚举，不是 HCI 类型：
  `0x10 IN_EVT, 0x11 IN_ACL, 0x12 IN_SCO, 0x17 IN_ISO, 0x20 OUT_CMD,
  0x21 OUT_ACL, 0x22 OUT_SCO, 0x2D OUT_ISO`。
- 方向：`IN_*` = 1，其余 = 0；输出 btsnoop flags 只有方向位（丢失 command/event 位，
  但 H4 类型字节仍可区分）。
- 首包时间：`t_first = last_timestamp + OFFSET - sum(deltas)`，再逐条加回
  （两遍扫描）。
- 官方实现：AOSP `system/tools/scripts/btsnooz.py`。
- 本工具：`infrastructure/btsnoop/btsnooz.py` 自动识别原始 btsnooz、裸 base64、
  bugreport 标记块；解码为临时 H4 文件后走同一解析管线，关闭时删除临时文件。

### 现代 `btsnooz_hci.log`（Android 13+）

不是压缩格式：就是普通 btsnoop（magic + version 1 + datalink 1002），
记录 `included_length` 被截断（约 150 字节/条），`orig_len > incl_len`。
本工具按普通 btsnoop 解析，无需特殊处理。

## 7. Android 文件位置

| 版本 | 路径/行为 |
|------|-----------|
| 6–7 | `/sdcard/btsnoop_hci.log`（`BtSnoopFileName`） |
| 8–9 | `/data/misc/bluetooth/logs/btsnoop_hci.log`，轮转 `.last` |
| 10+ | 同路径；`persist.bluetooth.btsnooplogmode=disabled/filtered/full/kernel` |
| 13+ | 另有 `/data/misc/bluetooth/logs/btsnooz_hci.log`（常开、截断、12h 保留） |
| Bugreport | `FS/data/misc/bluetooth/logs/` 下同名文件；老版本内联 base64 btsnooz |

`btsnoop_hci.log.filtered.last` 比当前文件更旧，拼接顺序错误会破坏时间单调性。

## 8. 真实世界坑位（已逐条评估）

1. `included_length` 含类型字节——最常见的 off-by-one。
2. filtered 模式故意截断 ACL（约 9/15 字节），`orig_len` 仍为完整长度。
3. `orig_len > incl_len` 是截断信号，不是解析错误。
4. 零/非法时间戳（RTC 未设置）；Unix-µs 与 year-0 混用。
5. CLOCK_REALTIME 可回拨，时间戳非单调。
6. 朴素 `cat` 会把第二个 16 字节文件头拼进流中——需要重同步。
7. 尾部记录被截断（掉电/崩溃）。
8. 声明 1002 但缺少类型字节，或声明 1001 却带类型字节。
9. Android `cum_drops` 恒 0，不能当丢包统计。
10. btsnooz 类型字节不是 HCI 类型字节。
11. btsnooz v1 无 `packet_length`，截断不可见。
12. btsnooz 输出 flags 丢 command/event 位。
13. 2001 btmon 的 flags 是 opcode/adapter，不是方向。
14. 空日志可以只有 16 字节文件头，合法。
15. 未知/厂商类型字节应保留，不应中断。
16. ACL 分片 PB 语义：Core 5.4 为 0/2 首片、1 续片、3 保留。

### 本工具的实现选择

| 坑位 | 处理 |
|------|------|
| 类型字节 | H4 剥离；H1 不剥离 |
| 1002 缺类型字节 | 首字节不在 1–5 时回退 H1 推断，并在 notes 计数 |
| 拼接文件头 | `iter_records` 检测 magic，跳过 16 字节并记 note |
| 截断/超大记录 | `incl_len > 1 MiB` 或越过 EOF → 停止并计 skipped |
| 时间戳 | year-0 / Unix 阈值 + `inferred` 标记 |
| btsnooz | 自动识别并转临时 btsnoop |
| 未知包类型 | 保留原值，category=UNKNOWN |

## 9. 实测验证

| 文件 | 大小 | 记录 | datalink | 结果 |
|------|------|------|----------|------|
| `mini_h4.log`（btsnoop-decoder 仓库） | 3,852 B | 69 | 1002 | 22 Command + 47 Event |
| `mini_h1.log`（esphome-jbd-bms） | 9,154 B | 214 | 1001 | 214 ACL·ATT（PB 修复后） |
| `govee.log`（GoveeBTTempLogger） | 935,870 B | 17,077 | 1002 | 174 Cmd + 1,375 Evt + 15,524 ATT + 4 信令；5 个连接 |

下载地址见 [sample-data.md](sample-data.md)。这些文件仅用于人工冒烟，不进入单测。

## 10. 来源

- Symbian btsnoop 规范（Wireshark 镜像）：
  https://gitlab.com/wireshark/wireshark/uploads/6d44fa94c164b58516e8577f44a6ccdc/btmodified_rfc1761.txt
- Wireshark wiretap/btsnoop.c：
  https://gitlab.com/wireshark/wireshark/-/blob/master/wiretap/btsnoop.c
- AOSP btsnoop writer（Android 10）：
  https://android.googlesource.com/platform/system/bt/+/refs/tags/android-10.0.0_r47/hci/src/btsnoop.cc
- AOSP GD snoop_logger（当前）：
  https://android.googlesource.com/platform/packages/modules/Bluetooth/+/refs/heads/main/system/gd/hal/snoop_logger.cc
- AOSP btsnooz.py：
  https://android.googlesource.com/platform/packages/modules/Bluetooth/+/refs/heads/main/system/tools/scripts/btsnooz.py
- Android 调试文档：
  https://source.android.com/docs/core/connect/bluetooth/verifying_debugging
- Linux HCI 包类型：
  https://github.com/torvalds/linux/blob/master/include/net/bluetooth/hci.h
