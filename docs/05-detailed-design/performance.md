# 性能实测

环境：macOS 27.2 / Apple Silicon arm64 / Python 3.14.7，
文件系统缓存预热。命令：

```bash
python3 tools/bench_index.py --records 200000
python3 tools/bench_index.py --records 1000000
```

合成语料：首条 LE Connection Complete，其后按 40% ATT 通知、30% LE 命令、
20% Command Complete、10% 广播报告混合；时间戳 year-0，步长 1 ms。

## 结果

| 指标 | 目标 | 200k | 1M | 结论 |
|------|------|------|----|------|
| 文件大小 | — | 7.0 MB | 35.1 MB | — |
| 打开 + 索引 | ≤15 s | 1.00 s | **5.02 s** | ✓ |
| 索引吞吐 | — | 201k 条/s | 199k 条/s | — |
| 文本查询 `att` | ≤1 s | 55 ms | **279 ms** | ✓ |
| `status!=0` | ≤1 s | 9 ms | 44 ms | ✓ |
| `handle:0x40` | ≤1 s | 8 ms | 40 ms | ✓ |
| `opcode:0x200a` | ≤1 s | 10 ms | 50 ms | ✓ |
| `cat:att` | ≤1 s | 8 ms | 43 ms | ✓ |
| 查询 + 1000 行页 | 渲染 ≤100 ms | 57 ms | 280 ms（含 279 ms 查询） | 渲染约 3 ms ✓ |
| 详情 ×200 | ≤200 ms/条 | 2.2 ms 总 | 2.2 ms 总 | ✓ |
| CSV 4 列 | ≥30k 行/s | 306k 行/s | **312k 行/s** | ✓ |
| 峰值 RSS（基准进程） | — | 93 MB | **298 MB** | 见下 |
| 实际打开内存估算 | ≤250 MB | — | ≈228 MB | ✓（基准自身另占 70 MB） |

> 峰值 RSS 包含基准脚本持有的 `builder` 字节（35 MB）与 `data` 副本（35 MB）。
> 真实 GUI/CLI 打开文件只保留 mmap + 索引数组 + 摘要池，约 229 MB。

## 内存构成（1M 条）

| 项 | 估算 |
|----|------|
| 列式数组（17 个字段，含 att_handle/特征/服务 UUID） | ~57 MB |
| 摘要 offsets | 8 MB |
| 摘要文本池（UTF-8） | ~30 MB |
| mmap 文件 | 35 MB（虚拟内存，常驻随访问） |
| Python 解释器/模块/缓存 | ~20 MB |
| 峰值时 builder → index 交接 | 无额外拷贝（TextPool 保留 bytearray） |
| **合计** | **~150–230 MB**（实测峰值反推约 228 MB） |

## 真实文件

| 文件 | 大小 | 记录 | 打开耗时 | 分类 |
|------|------|------|----------|------|
| mini_h4.log | 3.8 KB | 69 | 6 ms | 22 Cmd / 47 Evt |
| mini_h1.log | 9.1 KB | 214 | 1.4 ms | 214 ACL·ATT |
| govee.log | 936 KB | 17,077 | 89 ms | 174 Cmd / 1,375 Evt / 15,524 ATT / 4 信令 |

## GUI 渲染

- 每页 1000 行：`Treeview` 插入 + 标签着色，实测 < 10 ms（Tk 8.5，macOS）。
- 删除旧页按 1000 行/批，避免一次传 1000+ 参数。
- 详情树/hex：普通记录 < 2 ms；64 KiB 上限的 hex dump 文本构建 < 5 ms。
- 搜索输入 250 ms 防抖；旧任务通过 generation 丢弃结果。

## G 级模式（磁盘列索引）

文件/目录总大小 ≥ `HCI_DISK_THRESHOLD_MB`（默认 200 MB）自动切到
`DiskRecordIndexBuilder → MmapRecordIndex`；`HCI_INDEX_MODE=disk|memory|auto` 强制。
列按 100k 条块写临时文件，摘要池 1 MB 块；查询时 mmap/memoryview，关闭即删临时目录。

| 指标 | 1M（disk） | 5M（disk） | 说明 |
|------|-----------|-----------|------|
| 索引 | 5.67 s（177k 条/s） | 28.9 s（173k 条/s） | 比内存慢 ~13% |
| 文本查询 `att` | 0.29 s | 1.52 s | 摘要池 mmap 正则 |
| 结构化查询 | 49–62 ms | 0.25–0.31 s | 全表数组扫描 |
| CSV 4 列 | 306k 行/s | 300k 行/s | 流式 |
| 峰值 RSS（基准进程） | 280 MB | 1084 MB | 含基准自身 70/350 MB + mmap 页缓存 |

> 5M 的 RSS 主要是 mmap 文件页（查询触碰的列+摘要池），属于可回收的 file-backed
> 内存，不是 Python 堆；堆只保留 ~10 MB 写缓冲。10M/20M 首次索引约 58/115 s，
> 临时列文件约 850 MB/1.7 GB（关闭删除）。

优化（已实现）：
- 空查询/`ALL` 导出用 `range`，不物化 N 长度命中数组。
- 单调时间用 bisect 裁剪候选；文本命中数组再裁剪。
- 摘要池 >8 MB 分块扫描，每块检查取消；GUI 新查询取消旧查询。

未实现（后续优先级）：
1. `.hciidx` 持久化缓存（二次打开 <1 s）、摘要 interning（文本查询 ~10x，索引再省 ~40%）。
2. >512 MB 首屏预览（先头部扫描 + 前 1M 条解码，后台补全）。
3. 选择性 postings（handle/att_handle/uuid/status），结构化查询 10M+ 降到 ms 级。
4. 目录并行索引（每文件 worker，最多 4 个）。

## 未达/风险项

| 项 | 说明 |
|----|------|
| 1M 条打开 4.7 s | 目标内，但用户仍可感知；UI 有进度与取消 |
| 深度搜索 | 需要逐条读 payload + hex，1M 条约数秒；后台 + 可取消 |
| 超大 payload 详情 | hex 截断到 64 KiB，避免 Text 控件卡顿 |
| Tk 8.5 | 本机可用；个别 macOS + Tk 组合可能挂起，推荐 Tk 8.6+ |
| H1 SCO | flags 无法区分 SCO，按 ACL 归类 |

## 复现

```bash
python3 tools/bench_index.py --records 200000
python3 tools/bench_index.py --records 1000000
```

脚本输出：索引耗时/吞吐、各查询耗时、1000 行页、详情 200 次、CSV 行/s、
峰值 RSS。修改语料比例或记录大小后请重新回填本表。
