# ADR-0004 浅解码索引 + 深解码按需

- 状态：Accepted
- 日期：2026-12-14
- 相关：`docs/05-detailed-design/decoding-pipeline.md`

## Context

目标：100 万条记录的日志可打开、可搜索、可翻页。若索引阶段对每条记录做完整解码
（跨分片 L2CAP 重组、ATT/SMP 全部字段、SDP BER 解析），纯 Python 会慢一个数量级，
且大量结果永远不会被查看。反过来，若只存原始字节，搜索「ATT Write」需要每次全量解码，
交互延迟不可接受。

## Options

1. **全量深解码后建索引**：搜索最快，打开最慢，内存大。
2. **只存原始字节，查询时解码**：打开快，搜索慢且每次重复。
3. **两阶段：浅解码建索引 + 详情按需深解码**：折中。
4. **后台渐进深解码**：打开后继续补全，复杂度高，结果到达时间不确定。

## Decision

选 3：
- **浅解码**（索引线程）：解析 HCI 包头、命令 opcode/OGF、事件码/LE 子事件、
  Command Complete/Status 的 status 与关联 opcode、ACL handle/PB/BC、首分片的
  L2CAP CID、ATT/SMP 操作码与关键 handle。产出 `RecordFacts` + 一行 `summary`。
  不做跨记录重组，不做完整参数树。
- **深解码**（详情/导出按需）：完整参数、分层树、ACL 跨分片重组（向前回溯同
  handle/方向直到 PB=first）、SDP/RFCOMM 尽力解析。
- 索引用列式数组 + 紧凑文本池，不保存 Python 对象列表。
- 深搜索（扫描 raw payload）作为显式开关，后台执行、可取消。

## Consequences

正面：
- 打开速度与内存可控；搜索只扫数组和摘要文本。
- 详情仍然完整，且只对用户实际查看的记录付出成本。
- 分类/统计在索引期一次算好。

代价：
- 摘要可能不完整（例如 ATT 长写跨分片时，续片摘要为 `ACL continuation`）。
- 深度搜索与浅层搜索语义不同，UI 必须明确标示。
- 两套解码入口（`ShallowDecoder` / `ProtocolDecoder`）需要共享常量表，避免漂移。
