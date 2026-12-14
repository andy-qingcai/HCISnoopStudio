# ADR-0005 时间戳归一化：year-0 与 Unix 的阈值判定

- 状态：Accepted
- 日期：2026-12-14
- 相关：[btsnoop-format.md](../../02-research/btsnoop-format.md)、`infrastructure/btsnoop/timestamp.py`

## Context

btsnoop 规范说时间戳是“year 0 起的微秒”；Android 在写入前加
`0x00DCDDB30F2F8000`，因此标准 Android 日志是 year-0。第三方工具可能直接写
Unix 微秒；早期启动 RTC 未设置会出现 0。Wireshark 无条件减常量，对 Unix-µs 日志
会显示成 1970 前的荒谬时间。

本工具需要：
- 正确显示 Android 日志；
- 兼容 Unix-µs 日志；
- 明确告诉用户“这是推断的”；
- 索引 1M 条时不能逐条 `datetime`（慢且占内存）。

## Options

1. 只按规范 year-0：Unix-µs 日志全部错 60 倍。
2. 只按 Unix：Android 日志全部错到未来。
3. 逐条用 datetime/时区猜测：慢，且没有额外信息。
4. **量级阈值 + 记录约定**：两个约定在现代抓包中相差约 60 倍，无歧义。

## Decision

选 4：

```python
OFFSET = 0x00DCDDB30F2F8000  # 62,168,256,000,000,000 µs
if raw <= 0            -> Unix 0，inferred
elif raw >= OFFSET     -> year-0，unix_us = raw - OFFSET
else                   -> Unix µs
```

- 存 `Timestamp(raw_us, utc_ns, time_base, inferred)`；索引只存 `utc_ns`（int64）
  与 `raw_us`/`time_base`（供详情还原），不做逐条 datetime。
- `utc_ns` 超出 2000–2100 时 `inferred=True`；UI 状态栏显示约定。
- 显示层支持 UTC / 本地 / 相对首条毫秒。

## Consequences

正面：
- Android 与第三方 Unix 日志都能正确显示。
- 索引期只有整数运算，1M 条无 datetime 开销。
- 用户能看到“时间戳: year-0 / Unix（推断）”。

代价：
- 若日志写的是“2000 起的微秒”，会被当成 year-0（显示到 3970 年），
  由 `inferred=True` 提示异常；v1 不做第三种约定的自动修正。
- 生态常量与朴素 proleptic Gregorian 计算差 12 天；因为 Android/Wireshark 使用
  同一常量，本工具跟随生态，保证互操作（详见格式调研）。
- 时间戳可回拨（CLOCK_REALTIME），索引不强制单调，只统计 `out_of_order`。
