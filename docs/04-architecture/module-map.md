# 模块映射（实现状态）

> 状态：v1 全部完成（2026-12-14）。路径相对仓库根。

## domain（零 IO / 零 UI 依赖）

| 文件 | 内容 | 状态 |
|------|------|------|
| `domain/errors.py` | `DomainError` 及子类（格式/截断/查询/取消/重组） | 完成 |
| `domain/model/enums.py` | PacketType、Direction、Category、TimeBase、DatalinkType、SortKey | 完成 |
| `domain/model/values.py` | BtAddress、Handle、Status、TimeRange、L2capCid、Timestamp、RecordFlags、CaptureId/Header | 完成 |
| `domain/model/capture.py` | Capture 聚合根 | 完成 |
| `domain/model/record.py` | RecordHeader、RecordFacts、SnoopRecord | 完成 |
| `domain/model/packet.py` | AclFragment（PB/BC 语义）、LayerNode、HciCommand/Event、DecodedPacket | 完成 |
| `domain/model/connection.py` | ConnectionEpoch | 完成 |
| `domain/model/gatt.py` | GattUuid、GattUuidFilter、RegexFilter（Base UUID 展开/正则） | 完成 |
| `domain/model/query.py` | AddressFilter、StatusPredicate、LogQuery（含 ATT/UUID/正则）、QueryResult、RecordPage | 完成 |
| `domain/model/statistics.py` | CaptureStatistics | 完成 |
| `domain/ports.py` | RecordIndexView、CaptureRepository、进度/取消回调 | 完成 |
| `domain/services/tables.py` | HCI/ATT/SMP/L2CAP 常量表、Command Complete 返回参数 | 完成 |
| `domain/services/gatt_parser.py` | ATT PDU 检查、GATT UUID 启发式提取、值搜索文本 | 完成 |
| `domain/services/decoder.py` | ShallowDecoder、ProtocolDecoder、AclStreamReassembler、hex dump | 完成 |
| `domain/services/connections.py` | ConnectionResolver（handle↔address、复用） | 完成 |
| `domain/services/summarizer.py` | 索引期统计累加 | 完成 |
| `domain/services/query_parser.py` | 搜索框 mini-language 解析 | 完成 |
| `domain/services/query_matcher.py` | 数组过滤 + 摘要池正则 + 深度搜索 + 排序 | 完成 |

## application（用例编排，不依赖 UI/基础设施）

| 文件 | 内容 | 状态 |
|------|------|------|
| `application/dto.py` | CaptureInfo、RecordRow、PageResult、RecordDetail、ConnectionRow、ExportReport | 完成 |
| `application/session.py` | CaptureSession（capture + repository + matcher + 当前 query/result） | 完成 |
| `application/open_capture.py` | OpenCapture | 完成 |
| `application/query_records.py` | QueryRecords、offset/limit 行构建、payload 过滤接入、进度 | 完成 |
| `application/acl.py` | ACL→L2CAP 重组（详情/过滤器共用） | 完成 |
| `application/get_detail.py` | GetRecordDetail | 完成 |
| `application/payload_filter.py` | AttInspector、RecordPayloadFilter（UUID/值/报文正则/deep） | 完成 |
| `application/export_records.py` | ExportScope/Column、ExportRecords、行投影 | 完成 |
| `application/timefmt.py` | UTC/local/相对时间、人类可读时长 | 完成 |
| `application/ports.py` | CsvExportPort | 完成 |

## infrastructure（适配器）

| 文件 | 内容 | 状态 |
|------|------|------|
| `infrastructure/btsnoop/reader.py` | mmap 读取、头校验、H1/H4、拼接重同步、1 MiB 上限 | 完成 |
| `infrastructure/btsnoop/timestamp.py` | year-0/Unix 归一化 + 常量 | 完成 |
| `infrastructure/btsnoop/repository.py` | 单文件/目录门面：单遍索引、按需 payload、磁盘模式选择、来源标签 | 完成 |
| `infrastructure/btsnoop/folder.py` | 目录/zip/gz 发现、k 路时间归并、去重、来源映射、scan | 完成 |
| `infrastructure/btsnoop/btsnooz.py` | v1/v2 解压、base64/bugreport 提取、临时转换 | 完成 |
| `infrastructure/index/text_pool.py` | UTF-8 摘要池（bytearray + offsets） | 完成 |
| `infrastructure/index/record_index.py` | 内存列式索引 + builder + shared view mixin | 完成 |
| `infrastructure/index/disk_index.py` | 磁盘分块列写 + mmap 只读索引（G 级默认） | 完成 |
| `infrastructure/export/csv_exporter.py` | 流式 CSV、`.part` 原子替换、取消删除 | 完成 |
| `infrastructure/settings.py` | 用户偏好 JSON（失败静默） | 完成 |

## presentation

| 文件 | 内容 | 状态 |
|------|------|------|
| `presentation/cli.py` | `gui/info/export/btsnooz/selftest` 子命令 | 完成 |
| `presentation/gui/app.py` | Tk 启动、tkinter 缺失提示 | 完成 |
| `presentation/gui/main_window.py` | 菜单/工具栏/分页表/详情/Hex/状态栏 | 完成 |
| `presentation/gui/controller.py` | UI 无关状态机：打开/查询/分页/详情/导出、generation 防陈旧 | 完成 |
| `presentation/gui/tasks.py` | 单 worker 线程 + 消息队列 + 取消 | 完成 |
| `presentation/gui/dialogs.py` | 导出范围/列/路径对话框 | 完成 |
| `presentation/gui/theme.py` | Aurora 主题：Palette、ttk 样式、渐变头部、类别/标签配色 | 完成 |

## 其他

| 文件 | 内容 | 状态 |
|------|------|------|
| `hci_analyzer/__main__.py` | `python -m hci_analyzer` | 完成 |
| `hci_analyzer/main.py` | 组合入口 | 完成 |
| `run.sh` | 自动挑选带 tkinter 的 Python | 完成 |
| `tests/support/btsnoop_builder.py` | 合成 H4/H1/ATT/SMP/SCO/ISO 语料 | 完成 |
| `tests/test_*.py` | 16 个测试文件 / 109 个用例（含 GATT、目录合并、磁盘索引、CLI、时间过滤） | 完成 |
| `tools/build_dist.py` | zipapp + 启动器 + team zip 构建 | 完成 |
| `pyproject.toml` / `Makefile` | pip console scripts、test/bench/package 目标 | 完成 |
| `dist/` | `hci_snoop_studio.pyz`、`hci-studio`、`.command`、`install.sh`、team zip | 构建产物 |
| `tools/make_samples.py` | 生成 `samples/demo.btsnoop` | 完成 |
| `tools/bench_index.py` | 合成大文件基准 | 完成 |
