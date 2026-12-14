# 用例

系统边界：本地桌面应用，输入一个 btsnoop 文件（或 Android bugreport 中的 btsnooz），
输出可视化浏览与 CSV。不连接设备、不联网。

## 参与者

- 用户（GUI）
- 脚本（CLI）
- 文件系统（日志、导出目标）
- 时钟/时区（显示）

## UC-1 打开并索引日志

**触发**：用户选择文件 / CLI 指定路径。

**主流程**：
1. 应用层 `OpenCapture` 校验路径、大小、可读性。
2. 基础设施 `BtsnoopReader` 读取 16 字节文件头，识别 magic/version/datalink。
3. 流式扫描记录头，构建 `RecordIndex`（offset、时间、长度、flags、包类型）。
4. 对每条记录执行浅解码，生成 `RecordFacts`（类别、子类型、status、handle、摘要），
   写入索引的列式数组与文本池。
5. 建立 `ConnectionEpoch` 表与 `CaptureStatistics`。
6. 返回 `CaptureSession` DTO；UI 展示首页并填充筛选/统计面板。

**异常**：
- magic 不符 → `UnsupportedFormatError`，提示可能是 pcap/H4/文本日志。
- 版本 != 1 → 警告但尝试按 v1 解析。
- datalink 不在 {1001,1002} → 明确报错（v1 不支持）。
- 截断记录 → 停止扫描，保留已解析部分，`skipped_records` 计数。
- 空文件/零记录 → 正常打开，显示空状态。

**后置**：文件保持只读；索引常驻内存；原始字节按需从 mmap 读取。

## UC-2 查询/筛选/翻页

**触发**：搜索框输入、筛选控件变化、翻页。

**主流程**：
1. UI 将控件状态编译为 `LogQuery`（文本、类别、方向、连接 handle/epoch、ATT
   handle/range、地址、GATT UUID、值/报文正则、status、时间范围、deep）。
2. 应用层 `QueryRecords` 调用领域 `QueryMatcher` 扫描索引（结构化字段 + 摘要文本）。
3. 返回命中索引列表 + 总数；按页切片生成 `RecordPage` DTO（含每行显示摘要）。
4. UI 只渲染当前页，更新分页控件。

**规则**：
- 空查询 = 全部记录。
- 多条件 AND；类别集合内部 OR。
- 自由文本对摘要/名称/地址/handle 做大小写不敏感子串匹配。
- 深度搜索：额外在后台扫描原始 payload 的 hex；命中集合与浅层结果取 AND。

**性能**：结构化/摘要搜索线性扫描数组，100 万条目标 < 1 s；深度搜索后台线程，
每 5 万条检查取消标志。

## UC-3 查看记录详情

**触发**：选中表格行。

**主流程**：
1. 应用层 `GetRecordDetail(index)`。
2. 仓储从 mmap 读取该记录完整字节（included_length）。
3. 领域 `ProtocolDecoder` 解码 HCI 层；若是 ACL，`AclStreamReassembler` 向前回溯
   同 handle/方向的分片直到 PB=first，重组 L2CAP PDU。
4. 逐层解码 ATT/SMP/RFCOMM/SDP（尽力而为，未知保留 raw）。
5. 返回 `RecordDetail` DTO：头字段、解码树节点、hex、涉及分片范围。
6. UI 渲染树与 hex。

**异常**：前序分片缺失/被截断 → 标注 `incomplete reassembly`，仅解码已有字节。

## UC-4 导出 CSV

**触发**：菜单「导出」/ CLI `export`。

**主流程**：
1. 用户选择范围（全部/筛选/选中）、列、时间格式、目标路径。
2. 应用层 `ExportRecords` 复用同一 `LogQuery` 得到命中索引；若为选中则使用给定索引集。
3. 基础设施 `CsvExporter` 流式写：每行按需读取/解码记录，`csv.writer` 转义；
   可选 `gatt_uuid`/`att_value_hex` 走 ATT 重组，delta 列按匹配结果分组计算。
4. 周期性上报进度；可取消（删除半成品或保留并标注由用户选择，默认删除）。
5. 完成：返回行数、路径、耗时。

**约束**：不把全部行载入内存；raw hex 为可选列；时间列遵循当前显示设置。

## UC-5 统计与连接列表

**触发**：打开完成后自动计算；筛选变化时可选重算（仅对命中集）。

**主流程**：
1. `SummarizeCapture` 遍历 `RecordFacts` 累加计数（类别、status、Top opcode/event）。
2. `ConnectionResolver` 在索引阶段已生成 `ConnectionEpoch`；统计面板只读展示。
3. 点击某类别/连接 → 生成对应 `LogQuery` 并触发 UC-2。

## UC-6 CLI 自动化

```
python -m hci_analyzer info   <file>
python -m hci_analyzer export <file> --out out.csv [--query Q] [--all]
python -m hci_analyzer selftest
```

- `info`：打印头部、记录数、时间范围、类别统计（JSON 可选）。
- `export`：无 GUI 执行 UC-4。
- `selftest`：构造合成日志，走一遍打开→查询→详情→导出，断言关键值。

## UC-7 打开目录 / zip / gz（多文件）

**触发**：用户选择文件夹/zip.gz，或 CLI 传入目录。

1. 递归发现候选：btsnoop magic、btsnooz、bugreport 文本、zip 成员、gz。
2. 文件级 SHA-256 去重；逐文件 prepare/打开 reader。
3. heapq 按归一化 UTC 纳秒 k 路归并；最近 100k 条 payload 哈希窗口去重。
4. 单份 ShallowDecoder/ConnectionResolver/IndexBuilder 处理合并流；
   记录 source_id + 源偏移。
5. 统计/notes 汇总；GUI/CLI 用同一 CaptureSession。

异常：无捕获、zip 损坏、单文件读取失败 → 跳过并记 note；全部失败 → 格式错误。

## UC-8 时间范围过滤/导出

1. UI/CLI 把 `--from/--to`/`since/until` 解析为 `TimeRange`（每端独立相对/绝对）。
2. 单调时间索引用 bisect 得候选区间；否则全扫。
3. 与其它条件 AND；导出复用同一 query。
4. 半开区间；起点≥终点报语法错误。

## UC-9 Agent CLI

1. `scan` 只做发现/元数据；`query` 索引后返回分页 JSON；`export` 流式 CSV。
2. 参数在打开日志前校验；stdout 只放 JSON/CSV；进度 stderr。
3. 退出码 0/2/3；失败也输出 JSON envelope。

## 用例与领域对象映射

| 用例 | 应用服务 | 领域对象/服务 | 基础设施 |
|------|----------|---------------|----------|
| UC-1 | OpenCapture | Capture, RecordAnalyzer, ConnectionResolver | BtsnoopReader, RecordIndex |
| UC-2 | QueryRecords | LogQuery, QueryMatcher, RecordPayloadFilter | RecordIndex |
| UC-3 | GetRecordDetail | ProtocolDecoder, AclStreamReassembler | RecordPayloadReader |
| UC-4 | ExportRecords | LogQuery, RecordDetail | CsvExporter |
| UC-5 | SummarizeCapture | CaptureStatistics | — |
| UC-6 | 上述复用 | 同上 | CLI |
| UC-7 | OpenCapture | Capture, ConnectionResolver | FolderCaptureRepository |
| UC-8 | QueryRecords/ExportRecords | TimeRange, QueryMatcher | RecordIndex |
| UC-9 | CLI 组合 | LogQuery, QueryResult | cli.py |
