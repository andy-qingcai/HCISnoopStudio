# ADR-0006 查询：结构化数组 + 摘要池正则 + 可选深度搜索

- 状态：Accepted
- 日期：2026-12-14
- 相关：[index-and-search.md](../../05-detailed-design/index-and-search.md)

## Context

用户要“快速搜索”：
- 按 opcode/event/ATT opcode/handle/地址/方向/status/时间/长度；
- 自由文本（“att write”“pairing failed”）；
- 1M 条内交互级延迟；
- 还能按需扫描原始 payload（hex）。

可选方案：
1. 每次查询全量深解码：最灵活，但 1M 条 >10 s。
2. SQLite FTS5：查询强，但落盘、并发、临时库、构建开销。
3. 全量倒排索引：内存/构建成本高，收益有限。
4. 结构化列式数组 + 摘要文本池正则 + 深度搜索开关。

## Decision

选 4：

- 索引期把可搜索信息压成列式 `array` + UTF-8 摘要池（原始大小写）。
- 结构化条件在数组上单循环过滤；所有条件 AND；类别集合内部 OR。
- 文本条件用 `re` 的 bytes 模式 + `IGNORECASE` 扫整个摘要池（C 级），
  命中偏移用 `bisect` 映射回记录号；多词用有序数组求交。
- 地址过滤先经 `ConnectionEpoch` 解析成 epoch_id 集合，再查 `epoch_ids` 数组
  （正确处理 handle 复用）；同时用地址文本匹配摘要，覆盖没有 epoch 的
  广播报告地址。
- `deep` 开关：在浅层候选集上再读 payload，检查 hex 子串；后台线程、可取消。
- 结果用 `array('I')`；分页切片；排序用索引数组的 `sorted(key=...)`。
- 查询语法（`cat:`、`dir:`、`handle:`、`addr:`、`opcode:`、`event:`、`sub:`、
  `cid:`、`status!=0`、`t:`、`len:`、`deep`）在 `query_parser.py`。

## Consequences

正面：
- 1M 条：文本 0.29 s，结构化 40–48 ms，无落盘/清理。
- 结果集合内存 4 B/命中，不建行对象。
- 地址过滤按连接 epoch 语义正确。

代价：
- 自由文本只覆盖摘要，不覆盖完整 payload；需要时开 `deep`。
- 摘要策略决定了可搜索性：新增协议字段要同步更新摘要。
- `re.IGNORECASE` 对 bytes 只折叠 ASCII；HCI 摘要全 ASCII，够用。
- 命令等无连接 handle 的记录不参与 `addr:`/`epoch:` 过滤（语义正确，但用户需知道）。
- 同字段重复条件（如两个 `opcode:`）后者覆盖前者；v1 不报错。
