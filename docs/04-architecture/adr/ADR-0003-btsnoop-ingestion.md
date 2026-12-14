# ADR-0003 btsnoop 摄取：mmap 流式 + 单遍浅索引

- 状态：Accepted
- 日期：2026-12-14
- 相关：[btsnoop-format.md](../../02-research/btsnoop-format.md)、`infrastructure/btsnoop/reader.py`

## Context

Android HCI 日志通常是 1002（H4，带 1 字节类型），但也存在 1001（H1，无类型）、
拼接文件、截断记录、btsnooz（bugreport 压缩块）、声明 1002 却缺类型字节等脏数据。
目标是一次打开 100 万条记录 ≤15 s、内存 ≤250 MB，并能随机读取任一记录做详情/导出。

## Options

1. **`read()` 全文件到 `bytes`**：实现最简单，但 1 GB 日志直接占 1 GB，且无法按需随机读。
2. **逐记录 `read()` 流式**：内存低，但详情/导出需要重新扫描定位。
3. **`mmap` + 记录偏移数组**：内存映射由 OS 管理，随机读取 O(1)，偏移数组 8 B/条。
4. **先落 SQLite 再查**：随机访问好，但写放大、临时文件、并发与清理复杂。

## Decision

选 3，并做以下摄取策略：

- 文件头/记录头大端解析；前进按 `included_length`（含 H4 类型字节）。
- datalink 1002：剥离首字节作为 HCI 类型；1001：不剥离，按 flags 推断
  Command/Event/ACL（SCO 不可区分，标 ACL）。
- 1002 但首字节不在 1–5：回退 H1 推断并保留整段 payload，notes 计数。
- 记录头前若出现第二个 `btsnoop\0` magic（朴素 `cat` 拼接）：跳过 16 字节继续。
- `included_length > 1 MiB` 或越过 EOF：停止扫描，计 `skipped_records`，不崩溃。
- 单遍扫描同时：归一化时间戳 → 浅解码 → 连接 epoch → 列式索引 + 统计。
- payload 不常驻：只存 `data_offset` 到 repository 私有数组；`read_payload(index)`
  从 mmap 切片。
- btsnooz（原始/ base64 / bugreport 标记块）由 `prepare_capture` 解码为临时 H4 文件，
  走同一 reader；repository 关闭时删除临时文件。

## Consequences

正面：
- 1M 条 35 MB 合成日志索引 4.7 s；真实 936 KB 日志 89 ms。
- 详情/CSV 随机读，不需要二次扫描。
- 脏数据有明确降级路径，不中断。

代价：
- 记录偏移数组额外 8 MB/1M 条。
- 临时 btsnooz 文件需要清理（已实现）；`CaptureId.path` 保留用户原始路径。
- H1 的 SCO 无法识别（flags 只有 command/event/data），标 ACL；文档已说明。
- 拼接文件只处理“记录边界上的完整 16 字节头”，不对 payload 内部做模糊重同步
  （避免把 HCI 数据里的 magic 误判）。
