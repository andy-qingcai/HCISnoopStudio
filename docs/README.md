# 文档地图

本项目采用 DDD 分层，文档与代码同权：**先记录事实与取舍，再写实现**。任何协议常量、
格式细节都必须能追溯到来源（规范 / AOSP 源码 / 实测），任何架构选择都必须有 ADR。

## 阅读顺序

| # | 文档 | 回答什么问题 |
|---|------|--------------|
| 0 | [00-roadmap.md](00-roadmap.md) | 多 agent 反思后的功能优先级（已实现/下一批/不做） |
| 1 | [01-requirements/user-stories.md](01-requirements/user-stories.md) | 谁、为什么用、要什么 |
| 2 | [01-requirements/use-cases.md](01-requirements/use-cases.md) | 系统边界与主流程/异常流 |
| 3 | [02-research/btsnoop-format.md](02-research/btsnoop-format.md) | btsnoop 二进制格式、时间戳、btsnooz、Android 变体 |
| 4 | [02-research/hci-protocol-tables.md](02-research/hci-protocol-tables.md) | HCI/L2CAP/ATT/SMP 解码表与结构 |
| 5 | [02-research/prior-art-and-performance.md](02-research/prior-art-and-performance.md) | 既有工具做法、性能与 UI 先例 |
| 6 | [02-research/sample-data.md](02-research/sample-data.md) | 合成语料、真实公开样例、下载与验证 |
| 7 | [03-domain/ubiquitous-language.md](03-domain/ubiquitous-language.md) | 统一语言（代码命名以此为准） |
| 8 | [03-domain/domain-model.md](03-domain/domain-model.md) | 限界上下文、聚合、不变量、领域服务 |
| 9 | [04-architecture/architecture-overview.md](04-architecture/architecture-overview.md) | 分层、依赖规则、运行时视图 |
| 10 | [04-architecture/module-map.md](04-architecture/module-map.md) | 文件与职责映射（含状态） |
| 11 | [04-architecture/adr/](04-architecture/adr/) | 每个关键决策的上下文/选项/结论/代价 |
| 12 | [05-detailed-design/decoding-pipeline.md](05-detailed-design/decoding-pipeline.md) | 一条记录如何变成 Facts / Detail |
| 13 | [05-detailed-design/index-and-search.md](05-detailed-design/index-and-search.md) | 索引结构、查询语法、性能预算 |
| 14 | [05-detailed-design/gui.md](05-detailed-design/gui.md) | 界面布局、分页、线程模型 |
| 15 | [05-detailed-design/csv-export.md](05-detailed-design/csv-export.md) | CSV 列定义与导出语义 |
| 16 | [05-detailed-design/folder-merge.md](05-detailed-design/folder-merge.md) | 目录/zip 多文件发现、归并、去重、来源映射 |
| 17 | [05-detailed-design/cli-and-packaging.md](05-detailed-design/cli-and-packaging.md) | agent CLI 契约、JSON、退出码、打包布局 |
| 18 | [05-detailed-design/performance.md](05-detailed-design/performance.md) | 实测数据、G 级策略与目标达成情况 |
| 19 | [05-detailed-design/testing.md](05-detailed-design/testing.md) | 测试策略、合成语料、验收清单 |

## ADR 索引

| 编号 | 决策 |
|------|------|
| [ADR-0001](04-architecture/adr/ADR-0001-ddd-layering.md) | 务实 DDD 分层 |
| [ADR-0002](04-architecture/adr/ADR-0002-stdlib-only-tkinter.md) | 仅标准库 + tkinter，兼容 Python 3.9 |
| [ADR-0003](04-architecture/adr/ADR-0003-btsnoop-ingestion.md) | mmap 流式摄取、H1/H4、btsnooz |
| [ADR-0004](04-architecture/adr/ADR-0004-shallow-vs-deep-decode.md) | 浅解码索引 + 深解码按需 |
| [ADR-0005](04-architecture/adr/ADR-0005-timestamp-normalization.md) | year-0 / Unix 时间戳归一化 |
| [ADR-0006](04-architecture/adr/ADR-0006-query-and-search.md) | 数组过滤 + 摘要池正则 + 深度搜索 |
| [ADR-0007](04-architecture/adr/ADR-0007-virtualized-pagination.md) | 虚拟分页而非全量 Treeview |
| [ADR-0008](04-architecture/adr/ADR-0008-csv-streaming.md) | CSV 复用查询语义、流式写出 |
| [ADR-0009](04-architecture/adr/ADR-0009-gatt-aware-export.md) | GATT 感知筛选（ATT handle/UUID/值正则）与时间差导出 |
| [ADR-0010](04-architecture/adr/ADR-0010-folder-merge-and-time-filter.md) | 文件夹/zip 多文件归并与去重、时间范围 |
| [ADR-0011](04-architecture/adr/ADR-0011-agent-cli-and-packaging.md) | agent CLI/JSON 契约与 zipapp 打包 |
| [ADR-0012](04-architecture/adr/ADR-0012-large-log-disk-index.md) | G 级日志磁盘列索引、懒查询、时间裁剪 |

## 文档约定

- 语言：中文叙述，协议/代码术语保留英文。
- 事实性内容标注来源 URL；无法在线核实的写「实测」并给出复现方式。
- 设计决策遵循 ADR 模板：Context / Options / Decision / Consequences。
- 代码中的领域术语必须与 `ubiquitous-language.md` 一致；新增术语先改文档。
- 文档随代码演进：行为变化时同一提交内更新对应文档与 `module-map.md` 状态。
