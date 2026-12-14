# ADR-0010 文件夹多文件摄取、时间归并与去重

- 状态：Accepted
- 日期：2026-12-15
- 相关：[folder-merge.md](../../05-detailed-design/folder-merge.md)、`infrastructure/btsnoop/folder.py`

## Context

Android 抓包通常是一个目录：`btsnoop_hci.log`、`.last`、`.filtered`、`btsnooz_hci.log`，
或 bugreport `.zip` / `.gz`。用户需要把它们当成**一次捕获**按时间浏览、搜索、导出；
旋转日志有重叠记录，直接拼接会重复；不同文件可能混合 H1/H4 或不同时间戳约定。

## Options

1. 只允许选择单个文件：用户手工拼接，无法跨文件看连接/时间线。
2. 每文件独立打开、切换：统计/搜索不统一，跨文件连接断开。
3. **目录内全部发现 → k 路时间归并 → 单份索引**，记录级 `(source_id, offset)` 映射回源文件。
4. 先合并原始文件为一个大文件：重复写盘、无法增量去重、临时空间大。

## Decision

选 3：

- 递归发现：内容嗅探 btsnoop magic / btsnooz 头 / bugreport 标记 / 名称提示；
  支持 `.zip`（匹配 `btsnoop`/`btsnooz`/`bluetooth/logs`/`bugreport*.txt`，拒绝 symlink，
  单成员 512 MiB、总解压 2 GiB 上限）与 `.gz`（解压上限 2 GiB）。
- 文件级去重：完整文件 SHA-256 + 大小；完全相同的副本跳过并记 note。
- 记录级去重（仅多文件且默认开启）：最近 100,000 条窗口，
  键 = `(utc_ns, flags, orig_len, incl_len, blake2b(payload, 8B))`；
  `--no-dedupe` / `repo.dedupe=False` 可关闭。
- 用 `heapq` 对每文件记录流按归一化 UTC 纳秒做 k 路归并；`ShallowDecoder` 与
  `ConnectionResolver` 在合并流上只运行一次，PSM/GATT handle 映射和连接 epoch 跨文件生效。
- 合并索引中每条记录保留 `source_id` + 源文件 `data_offset`，`read_payload` 按源文件
  datalink 决定是否剥离 H4 类型字节；`source_label` 提供源文件名（CSV/JSON/表格列）。
- 记录数 32 MB 以上先用 `BtsnoopReader.estimate_records()` 扫 24 字节头得到总量估计，
  用于进度百分比与 ETA。
- 发现报文之前/后顺序按时间解决；重名/临时解压文件在关闭时清理。
- 索引模式由总大小决定（见 ADR-0012）。

## 时间范围（同一 ADR）

- `TimeRange` 每端独立带 `relative` 标志：`since:+1.5s` 相对合并捕获首条，
  `until:@1700000000` 绝对 Unix；允许混合。
- `--from/--to` 覆盖 query 内 `t:`/`since:` 的同侧边界；半开 `[from,to)`；
  起点≥终点 → 语法错误。
- 相对时间用 `Decimal` 解析到 ns；绝对 ISO naive 按 UTC（跨机器一致），
  其他时区显式 `Z`/`+08:00`。
- 单调时间索引用 `bisect` 把候选缩到区间；非单调索引仍全扫但逐条判断。

## Consequences

正面：
- 目录/zip/gz 可直接作为 `path` 打开，GUI/CLI 用例不变。
- 旋转日志重叠自动去重；跨文件连接 epoch 正确；导出/详情带来源文件名。
- 真实目录（3 个文件 17,342 条，混合 H1/H4）打开约 0.1 s。

代价：
- 记录级去重是最近 100k 窗口；相距很远的重复（如整份文件被拆分复制）不会被识别为记录重复
  （整文件重复已由文件哈希处理）。
- k 路归并假设单文件基本按时间有序；若单文件严重乱序，归并顺序按文件内顺序近似。
- 每个源文件保持 mmap 打开；最多 256 个源文件。
- 记录级去重需要逐条读 payload 计算 8 字节哈希（多文件时约 10–20% 额外 CPU）。
