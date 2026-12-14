# ADR-0001 采用 DDD 分层（务实版）

- 状态：Accepted
- 日期：2026-12-14
- 相关：`docs/03-domain/domain-model.md`、`docs/04-architecture/architecture-overview.md`

## Context

这是一个单机桌面工具，但核心价值在「协议知识 + 索引/查询」：HCI/L2CAP/ATT 解码规则会持续
增长，未来可能接入 pcap/H4/btsnooz 或换 UI。全部塞进一个 tkinter 文件能最快出活，但会导致：
- 协议常量、字节解析、表格渲染纠缠，无法无 GUI 测试；
- 大文件索引逻辑与 UI 线程耦合，性能问题难定位；
- 新增格式/导出方式要改 UI。

用户明确要求采用 DDD，并留档设计初衷。

## Options

1. **单文件脚本**：最快，但不可维护、不可测。
2. **MVC + 工具函数**：比单文件好，但领域知识仍散落，查询/解码规则会渗入控制器。
3. **完整 DDD（含事件溯源、CQRS、多限界上下文）**：对单机工具过度设计，接口爆炸。
4. **务实 DDD（分层 + 聚合 + 领域服务 + 端口/适配器，单上下文）**：保留领域隔离与可测试性，
   不引入框架与分布式概念。

## Decision

选 4：
- 单一限界上下文「HCI Capture Analysis」，内部按子域划模块。
- 四层：`domain → application → infrastructure/presentation`，依赖倒置用 `typing.Protocol` 端口。
- 聚合只有 `Capture`；`SnoopRecord`/`ConnectionEpoch` 为实体；其余尽量值对象。
- 领域服务承载协议解码、重组、查询匹配、统计。
- 不引入 ORM、事件总线、依赖注入容器；组合根手工装配。
- 用 `unittest` + AST 扫描守护依赖方向。

## Consequences

正面：
- 协议逻辑可在无 tkinter 环境完整测试（本机 Homebrew Python 无 Tk 也能跑测试）。
- 索引/查询可独立压测；UI 只消费 DTO。
- 新格式只需新增仓储适配器。

代价：
- 文件数量增加，简单改动可能跨 2–3 层。
- DTO 与领域对象存在映射代码。
- 对单人小工具而言，前期速度略慢；通过「只在有价值的边界抽象」控制成本
  （例如 `RecordIndex` 的列式实现不外泄，但也不为它造仓储接口）。
