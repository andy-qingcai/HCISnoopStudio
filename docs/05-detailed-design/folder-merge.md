# 文件夹 / 多文件合并设计

## 目标

把 Android 目录（`btsnoop_hci.log`、`.last`、`.filtered`、`btsnooz_hci.log`）、
bugreport `.zip`、`.gz` 当成**一次捕获**：统一时间线、统一查询/统计/导出，
同时保留每条记录的来源文件。

## 发现（discover）

`FolderCaptureRepository._discover(root)`：

- 文件：直接作为候选；目录：递归（跳过隐藏目录/文件），最多 256 个源文件。
- 内容嗅探：
  - `btsnoop\0` magic；
  - btsnooz 版本字节 1/2 + zlib CMF（原始 btsnooz）；
  - 名称含 `btsnoop/btsnooz/hci/snoop` 且内容含 `BTSNOOP_LOG_SUMMARY` 或 base64；
  - `.zip`：成员名含 `btsnoop/btsnooz/snoop_hci/bluetooth/logs/bugreport/.txt`，
    解压到临时目录（拒绝 symlink；单成员 ≤512 MiB，总解压 ≤2 GiB）；
  - `.gz`：解压到临时目录（输出 ≤2 GiB）。
- 不可读/不是捕获的文件跳过并记 note；一个都没有 → `UnsupportedFormatError`。
- 文件签名：大小 + 完整 SHA-256，完全相同的副本只保留一份。

## 归并（merge）

```
每个源文件: BtsnoopReader.iter_records()
    → normalize_timestamp(raw.ts_us, mtime)
    → heap key (utc_ns, source_id, local_index)
    ↓
heapq 逐条弹出（全局时间序）
    ↓
去重（多文件时）→ ShallowDecoder → ConnectionResolver
    ↓
一份 RecordIndexBuilder + 统计
    ↓
记录级 source_id / data_offset 数组（repository 私有）
```

- `ts.utc_ns` 已按文件分别归一化，因此 year-0 与 Unix-µs 文件可以混合排序。
- 单文件内部若时间戳回退，归并只能按文件内顺序（近似时间序）；索引会统计
  `out_of_order`。
- 32 MB 以上先调 `BtsnoopReader.estimate_records()` 扫记录头得到总量估计，用于
  GUI/CLI 进度百分比与 ETA。

## 去重（仅多文件，默认开启）

- 最近 100,000 条窗口（`OrderedDict`），键：
  `(utc_ns, flags, original_length, included_length, blake2b(payload, 8))`。
- 命中即跳过并计数；`--no-dedupe` / `repo.dedupe=False` 关闭。
- 文件级重复（整份拷贝）在此之前由完整 SHA-256 跳过。
- 窗口大小覆盖 Android 默认 65,535 条旋转重叠；相距很远的记录级重复不会识别。

## 来源映射与读取

- 合并索引第 i 条记录对应 `self._record_source[i]`（源 ID）和
  `self._record_offset[i]`（源文件绝对偏移）；长度来自合并索引 `lengths[i]`。
- `read_record_bytes`: 源 reader `read_indexed_bytes(offset,length)`。
- `read_payload`: 仅当该源 datalink=1002 且首字节是合法 H4 类型时剥离类型字节；
  H1 源不剥离。
- `source_label(i)`: 源文件 basename；导出 `file` 列/JSON `file`/表格“文件”列。
- zip/gz 解压出的临时文件在 repository `close()` 时删除。

## 连接与 GATT 状态

- `ConnectionResolver` 在合并流上运行一次：连接在 `.last` 开始、在 `.log` 结束也能
  正确闭合；handle 复用按时间产生多个 epoch。
- `ShallowDecoder` 在合并流上运行一次：L2CAP CID→PSM、特征 value handle→UUID、
  service 范围→UUID 的学习跨文件生效。发现之前的数据不回填（见 ADR-0009）。
- 捕获从 ACL 流量开始、没有 Connection Complete 时，`ensure_epoch` 会生成
  `inferred (no Connection Complete)` epoch，地址为 unknown。

## 统计与 notes

- 统计按去重后的合并记录计算；截断/错误/丢包与单文件一致。
- notes 包含：`merged N files: ...`、跳过文件数、去重记录数、混合 datalink、
  混合时间戳约定、推断 epoch 数、逐文件 btsnooz/zip/gz 说明。
- `Capture.id.path` 为输入目录/zip 路径，`size` 为输入文件总大小，
  `fingerprint` 为文件名+大小的 SHA-1 前 16 位（仅展示/缓存键用途）。

## 限制

- 单文件严重乱序时归并顺序是“文件内顺序”近似，不是全局排序。
- 记录去重窗口 100k；更远的重复需要 `--no-dedupe` 手工处理或后续持久化缓存。
- 不支持 zip 内嵌套 zip、加密 zip、7z/rar。
- 最多 256 个源；超出只提示并处理前 256 个。
