# 产品路线图（多 agent 反思结论）

> 2026-12-15 三路并行反思（产品缺口、G 级性能、CLI/打包）后整理。
> 标记：✅ 已实现；🔜 下一批；🧊 暂缓/条件触发。

## 已实现（本轮自主进化）

- ✅ 目录/zip/gz/btsnooz 导入；k 路时间归并、旋转日志去重、来源 `file` 列。
- ✅ 时间范围过滤/导出（GUI 时间行、CLI `--from/--to`、`since/until`、naive ISO=UTC）。
- ✅ G 级磁盘列索引（≥200 MB 自动）、懒空查询、时间 bisect 裁剪、文本分块取消、进度/ETA。
- ✅ Agent CLI：`scan/info/query/export --json`、typed 行、`offset/limit/next_offset`、
  退出码、失败 JSON、provenance、预校验、`--progress/--quiet`。
- ✅ 诊断摘要（错误 Top/截断，双击 status 过滤）、最近打开、保存/加载查询、F1 语法帮助、
  未知 key 相近建议。
- ✅ 截断记录标记/过滤/导出列；无 Connection Complete 时推断 epoch。
- ✅ 打包：zipapp、启动器（CLI 不强依赖 tkinter）、macOS `.command`、install.sh、team zip、
  Makefile、pyproject console scripts。

## P0：团队日常最需要，下一批

| 功能 | 价值 | 备注 |
|------|------|------|
| `.hciidx` 持久化缓存 | 二次打开 G 级日志 <1 s | 需格式版本/源指纹校验、原子写、只读 mmap |
| 首屏预览模式（>512 MB） | 先显示头部统计/前 1M 条，后台补全 | 明确“partial”横幅，禁用全量导出 |
| 摘要 interning | 文本查询 ~10x，索引内存再降 | 真实日志摘要高度重复；需唯一上限/回退 |
| 标注/书签 + Markdown 报告 | 团队分享证据 | 每捕获 sidecar，报告含查询/统计/证据行/限制 |
| 时间线/吞吐图 | 非专家一眼看问题窗口 | Tk Canvas 分桶；拖动选时间范围 |
| 保存查询/预设（CLI `--preset`） | 统一团队工作流 | GUI 已有保存/加载；CLI 待加 |

## P1：分析深度

| 功能 | 价值 |
|------|------|
| ATT 请求/响应配对与延迟（含 L2CAP signaling identifier、超时/未匹配） | GATT 问题定位 |
| 每连接 epoch 的 GATT 数据库树（服务/特征/描述符，128-bit） | 从 UUID 直接跳到 handle |
| 两条日志对比（先摘要 diff，后受限窗口序列 diff） | 好/坏日志回归 |
| 连接概览面板（role/时长/包数/错误/断开原因/吞吐） | 快速筛选链路 |
| 导出模板、JSONL、可见列导出 | 团队交付格式 |
| 选择性 postings（handle/att_handle/uuid/status） | 10M+ 查询 ms 级 |
| 4096 条/2 s 去重窗口可配置 + 逐文件去重统计 | 旋转日志更精确 |

## P2：条件触发

- HID report descriptor / report ID 解码（团队 HID 需求明确时）。
- LE Audio/ISO 流摘要与 CIS/BIS 关联（不做音频解码）。
- 目录并行索引（每文件 worker，最多 4 个；spawn，避免 macOS fork+Tk）。
- Canvas 虚拟滚动表格（当前分页已满足 1000–2000 行）。
- 本地 i18n 目录（中文/英文），字体大小/高对比。
- 可选 SQLite/FTS 后端（复杂过滤/排序），不作为默认。

## 明确不做

- 实时抓包/ADB 设备控制（保持离线分析，文档教如何抓日志）。
- 全协议栈 Wireshark 对等（完整 SDP BER/RFCOMM/OBEX/AVDTP/LE Audio 音频）。
- 云同步/账号/遥测/自动更新/在线协作（离线、本地 sidecar 报告）。
- 全包级 log diff / ML 根因推断（先做确定性诊断与摘要 diff）。
- 新 GUI 框架/图表库/pip 运行时依赖。
