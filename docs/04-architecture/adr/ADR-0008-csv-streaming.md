# ADR-0008 CSV 导出复用查询语义、流式写出

- 状态：Accepted
- 日期：2026-12-14
- 相关：`docs/05-detailed-design/csv-export.md`

## Context

用户需要「按需导出 CSV」：可能是全部、当前筛选、或选中行。常见错误是导出逻辑另写一套
过滤条件，导致导出内容与界面不一致；或在内存里拼完整张表，百万行时 OOM。

## Options

1. 导出时重新实现一套过滤：容易与 UI 漂移。
2. 让 UI 把当前可见行传给导出：只覆盖当前页，不满足「当前筛选全部」。
3. **导出接收同一个 `LogQuery`，复用 `QueryMatcher` 得到索引集；按索引流式生成行**。
4. 先写临时 SQLite 再导出：多余依赖与 IO。

## Decision

选 3：
- `ExportRecords` 用例的参数是 `(session, scope, query, selected_indices, columns, path)`。
  - `scope=ALL`：索引 0..N-1。
  - `scope=FILTERED`：`QueryMatcher` 的结果（默认）。
  - `scope=SELECTED`：UI 传入的索引集合。
- 逐行从 mmap 读记录、按需浅/深解码生成列值，`csv.writer` 直接写文件句柄；
  内存占用与行数无关。
- 列由 `CsvColumn` 枚举定义，未知列报错；`raw_hex` 为可选列（大文件慎用）。
- UTF-8，默认不写 BOM；`newline=''` 交给 `csv` 模块处理换行与引号。
- 取消时删除半成品文件（默认），避免留下看似完整的坏文件。

## Consequences

正面：导出与界面严格一致；百万行内存恒定；列可配置。

代价：导出时逐行解码，速度低于「索引直出」；raw hex 列会显著增大文件与耗时，
因此在 UI 中默认关闭并提示。
