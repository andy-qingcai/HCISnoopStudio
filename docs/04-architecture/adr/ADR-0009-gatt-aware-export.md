# ADR-0009 GATT 感知筛选与匹配报文时间差导出

- 状态：Accepted
- 日期：2026-12-15
- 相关：[index-and-search.md](../../05-detailed-design/index-and-search.md)、
  [csv-export.md](../../05-detailed-design/csv-export.md)

## Context

真实需求不是“按 HCI 类型导出”，而是按业务语义：

1. 只导出**某个连接**（BD_ADDR/epoch）中 **HID 某个 ATT 属性 handle** 的数据
   （例如 HID Report value handle `0x0014` 的通知）；
2. 只导出**某个 GATT UUID**（如 HID `0x1812`、Report `0x2A4D`）相关的报文，
   并允许对 UUID/值做**正则**匹配；
3. 在导出中给出这些匹配报文的**出现时间差**（连续两条、同组上一条、同组首条），
   用于分析 HID 报告周期、GATT 交互间隔。

原实现只有连接 handle/epoch、类别、opcode、摘要文本和每次内容的深度搜索，
无法表达 ATT 属性 handle、UUID 或 ATT value 正则，也没有 delta 列。

## Options

1. **全量深解码后过滤**：灵活，但 1M 条几十秒，且无法在表格中即时筛选。
2. **引入完整 GATT 数据库模型**（服务/特征/描述符/连接状态机）：能精确解析
   “这个 handle 属于哪个特征”，但要处理发现流程、缓存、MTU、多连接，超出 v1。
3. **索引加两列 + 按需 payload 检查**：`att_handle`、首个 16-bit UUID 进列式索引；
   UUID 正则/128-bit UUID/值正则/报文正则走 payload 检查（必要时 ACL 重组）。
   精确 16-bit UUID 与 ATT handle 走数组快路径。
4. **只提供原始 hex 正则**：用户可用但不知道 handle/UUID 语义，易错。

## Decision

选 3，并明确语义：

### 索引期（快）

- `ShallowDecoder` 对每个 ATT 首分片调用 `inspect_att`，产出：
  - `att_handle`：单 handle 操作直接取；发现响应取**第一个** entry 的 handle；
  - `uuid16`：报文中直接出现的 16-bit UUID，否则用本次捕获已学到的
    **特征 value_handle → UUID** 映射；
  - `service_uuid16`：本次捕获已学到的 **service handle 范围 → UUID** 映射；
  - 摘要追加 `handle=0x....`、`uuid=0x....`、`svc=0x....`。
- 发现响应在记录顺序中**先出现**时，后续同一 value handle 的通知/读写会自动带上
  UUID（HID Report 0x2A4D、服务 0x1812 等），因此 `uuid:` 可以筛到业务数据，
  而不只是发现报文。
- 新增 `att_handles`、`uuid16s`、`service_uuid16s` 三列 `array('i')`。
- 查询 `att_handle:0x0014`、`uuid:2a4d` 直接扫数组，1M 条 <50 ms。
- `value_regex`/`uuid:/regex/`/128-bit UUID/`packet_regex` 需要 payload：
  先用快条件缩小候选，再由 `RecordPayloadFilter` 逐条检查。

### 查询语法

| token | 语义 |
|-------|------|
| `att_opcode:0x1b` / `att:0x1b` | ATT 操作码（如 0x1B 通知） |
| `att_handle:0x14` | ATT 属性 handle 精确 |
| `att_handle:0x10-0x1f` | ATT handle 范围 |
| `uuid:2a4d` / `uuid:0x2A4D` / 完整 128-bit | GATT UUID 精确（16-bit 走索引） |
| `uuid:/2a4/` | UUID 正则（短/全 hex/canonical 三种文本形式） |
| `value:/temp=3\d/` | ATT value 正则（小写 hex / 大写 hex / 带空格 hex / ASCII） |
| `regex:/1B12/` | 整条报文（摘要 + payload hex + ASCII）正则 |
| `deep` | 额外扫描 payload hex 的自由文本（保留旧行为） |

所有条件 AND；`uuid:`/`value:` 隐含只匹配 ATT 记录。

### 导出

新增列：

- `att_handle`、`gatt_uuid`、`att_value_hex`
- `delta_prev_ms`：与上一条**导出结果**的时间差
- `delta_prev_group_ms`：与**同组上一条**的时间差
- `delta_first_ms`：与同组首条的时间差
- `occurrence`：同组序号（1 起）

组键：`(connection_epoch, att_handle, category, subtype)`。
ATT handle 缺失时为 -1；包含 subtype 可避免同一 handle 上的通知与读/写混组。

这样 `att_handle:0x0014` 的导出直接给出 HID 报告周期；`uuid:2a4d` 给出该特征
相关交互的间隔。

## Consequences

正面：
- 连接 + ATT handle 的 HID 导出是数组扫描，毫秒级。
- `uuid:2a4d`/`uuid:1812` 这类常见 16-bit GATT 过滤也走快路径；特征声明后的
  通知/读写会继承 UUID，`uuid:1812` 能直接筛出 HID 服务下的业务报文。
- 正则/128-bit/值过滤在后台可取消，且通常已被连接/handle/UUID 缩小候选。
- delta 列让“出现时间差”成为一等导出字段。

代价：
- `inspect_att` 使用启发式解析发现响应：特征声明值长度 5/19、包含声明 6/20、
  Read By Type/Group Type 的 UUID 直接字段；非标准厂商格式可能解析不到 UUID。
- 索引只保留**第一个直接 UUID** + 学习到的特征/服务 UUID；一个响应包包含多个
  不同 UUID 时，后续 UUID 只能通过 `uuid:/regex/` 的 payload 路径命中。
- UUID 映射按**记录顺序**学习：发现报文之前的数据不会回填 UUID；真实日志通常
  先发现后通信，影响很小。
- 映射按捕获内 handle 全局保存；多设备/多连接复用同一 handle 且 GATT 表不同时，
  可能串味。需要严格按连接隔离时，再加连接条件（GUI 连接下拉/`epoch:`）。
- `att_handle` 对多 entry 发现响应取第一个 entry；精确匹配第二个 entry 需用
  range 或 `uuid` 过滤。
- `gatt_uuid`/`att_value_hex` 列逐行做 ATT 重组，1M 行全选会明显变慢；
  仅按需勾选。
- delta 是“匹配结果之间”的差，不是全量报文的差；文档与列名均明确这一点。
