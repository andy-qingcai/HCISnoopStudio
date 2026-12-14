# ADR-0012 大日志：磁盘列索引、懒查询与时间裁剪

- 状态：Accepted
- 日期：2026-12-15
- 相关：[performance.md](../../05-detailed-design/performance.md)、
  `infrastructure/index/disk_index.py`、`domain/services/query_matcher.py`

## Context

内存列式索引约 60 MB/百万条（数组）+ 摘要池约 30 MB/百万条，另有源 mmap。
真实 Android 日志约 55 B/条：1 GB 约 18–20M 条 → 堆 1.8 GB+、构建峰值 2–4 GB、
首次打开 ~90–110 s。用户要求几百 MB 到 G 级日志仍可用，且渲染不能卡。

三路调研（性能 agent）结论：
- 头部扫描很快（~300 MB/s），按记录浅解码是 ~200k 条/s；瓶颈在单线程解码与内存。
- mmap 列扫描与内存 array 速度几乎相同（1.07x）；文本正则扫 mmap 与 bytes 相同。
- 摘要池是最大可变堆组件；摘要高度重复（真实样本 17k 条仅 354 种唯一摘要）。

## Options

1. 维持全内存：简单，G 级 OOM/抖动风险。
2. SQLite/FTS 侧车：入库快、查询强，但 SQL 查询逻辑重写、DB 体积大、FTS 平台差异。
3. **磁盘列索引（每列一个临时文件，分块写，mmap 只读访问）**：查询代码不变，
   `memoryview.cast` 当 Sequence 用；堆与记录数解耦，页面缓存由 OS 管理。
4. 分段索引/外部排序：更复杂，暂不需要。

## Decision

选 3 + 三项查询优化：

- **模式选择**：单文件大小或目录总文件 ≥ `HCI_DISK_THRESHOLD_MB`（默认 200 MB）
  自动使用 `DiskRecordIndexBuilder`；`HCI_INDEX_MODE=disk|memory|auto` 可强制。
  磁盘 builder 以 100k 条为块写 17 个列文件 + 1 MB 块写摘要池；
  `MmapRecordIndex` 用 `memoryview.cast`/mmap 暴露同样的 `RecordIndexView`。
  关闭仓库时释放 view/mmap 并删除临时目录。
- **懒空查询**：空查询且按记录号升序直接返回 `range(n)`，不物化 2000 万命中数组；
  导出 `scope=ALL` 同样迭代 `range`。
- **时间裁剪**：索引带 `timestamps_monotonic`；单调时用 `bisect` 把候选缩到
  `[lo, hi)` 记录区间（相对/绝对边界分别换算），文本命中数组也用 bisect 裁剪。
- **文本扫描可分块取消**：摘要池 >8 MB 时按 8 MB 块 + 重叠区扫描，每块检查取消，
  避免 worker 卡在单次 C 正则调用上。
- **进度/ETA**：≥32 MB 时先 `estimate_records()` 扫 24 B 记录头得到总量估计，
  进度回调上报估算总数；GUI 显示百分比/条数/ETA，CLI `--progress` 仅在 TTY。
- **暂缓**（记录在性能文档为后续 P1/P2）：`.hciidx` 持久化缓存、摘要 interning、
  预览/首屏采样模式、postings 倒排、单文件多进程分块。

## Consequences

正面：
- 索引堆内存与文件大小解耦（列数据在磁盘/页缓存，进程只持缓冲块 ~10 MB）。
- 1M 磁盘模式：索引 5.67 s（内存 5.02 s，+13%），查询/导出基本持平；5M 磁盘模式
  索引 28.9 s、文本查询 1.5 s、CSV 300k 行/s。
- 空查询首屏/导出不再创建 N 长度命中数组；时间过滤在单调日志上从全表扫描降为 bisect 区间。
- 取消/进度覆盖索引、文本、payload 深度扫描、导出。

代价：
- 首次打开仍为单线程 ~200k 条/s：1 GB 约 90–110 s（有进度/ETA/可取消）。
- 磁盘模式额外写 ~85 MB 临时文件/百万条（10M ≈ 850 MB），关闭即删；未做跨启动缓存。
- 磁盘模式 RSS 仍会受到页缓存影响（mmap 触碰页计入 RSS，但可回收，不是 Python 堆）。
- 摘要未做 interning：真实日志 5M 文本查询 ~1.5 s；如需 <100 ms 需后续 interning/postings。
