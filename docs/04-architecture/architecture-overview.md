# 架构总览

## 分层与依赖规则

```
┌────────────────────────────────────────────────────────────┐
│ presentation   tkinter GUI / CLI                           │
│  依赖 application 的用例与 DTO；只在这里 import tkinter      │
└───────────────────────────┬────────────────────────────────┘
                            ▼
┌────────────────────────────────────────────────────────────┐
│ application    用例编排、会话、进度端口、DTO                │
│  依赖 domain；不依赖 infrastructure 具体类                  │
└───────────────────────────┬────────────────────────────────┘
                            ▼
┌────────────────────────────────────────────────────────────┐
│ domain         实体/值对象/领域服务/仓储端口                │
│  只依赖 Python 标准库（struct/typing/collections/enum）     │
└───────────────────────────▲────────────────────────────────┘
                            │ 实现端口
┌───────────────────────────┴────────────────────────────────┐
│ infrastructure btsnoop 读取、索引、CSV、设置、时间归一化     │
│  依赖 domain；可依赖标准库 mmap/csv/json/datetime           │
└────────────────────────────────────────────────────────────┘
```

**依赖规则（由测试守护）**
1. `domain` 不得 import `tkinter` / `mmap` / `csv` / `application` / `infrastructure` / `presentation`。
2. `application` 不得 import `tkinter`，不得 import 基础设施具体模块；只认端口。
3. `presentation` 不直接读文件格式，不直接构造领域服务；通过用例。
4. 组合根 `main.py` 负责把基础设施实现注入应用服务，是唯一知道所有层的地方。

Python 没有编译期可见性，因此用 `tests/test_layering.py` 扫描 `ast` 的 import 语句做
架构守护（标准库 `ast` 即可）。

## 运行时视图

```
                 ┌────────────── GUI (main thread) ──────────────┐
                 │ MainWindow → Controller → UseCase (调用)      │
                 │      ▲                                        │
                 │      │ queue.Queue (progress/results)         │
                 └──────┼────────────────────────────────────────┘
                        │
             ┌──────────┴───────────┐
             │ worker thread        │
             │ OpenCapture/Query/   │
             │ Export（长任务）      │
             └──────────┬───────────┘
                        ▼
        BtsnoopReader(mmap) → RecordIndex → QueryMatcher
                        │
                        └── 领域解码器（纯函数/局部状态）
```

- 组合根 `BtsnoopCaptureRepository` 作为门面：单文件/目录/zip/gz 都走同一
  `CaptureRepository` 端口；`OpenCapture`/`QueryRecords`/`GetRecordDetail`/`ExportRecords`
  对调用方不变。
- **索引、查询、导出都在 worker thread**；Tk 主线程只做渲染。新查询会取消正在运行的
  旧查询（generation + cancel event），文本扫描按 8 MB 块检查取消。
- 跨线程通信只用 `queue.Queue` + `after()` 轮询；不直接操作 Tk 控件。
- 取消用 `threading.Event`；每个长循环每 N 条检查一次。
- 索引完成后，`CaptureSession` 只读，可被查询线程并发读取（数组读取安全）。

## 关键对象生命周期

| 阶段 | 对象 | 归属 |
|------|------|------|
| 打开 | `Capture`（含 `RecordIndex`） | `CaptureSession` 持有 |
| 索引 | `IndexBuilder`（基础设施）调用 `RecordAnalyzer`（领域） | worker 局部 |
| 查询 | `LogQuery` → `QueryResult(indices)` | 每次查询新建，UI 持有当前结果 |
| 详情 | `RecordDetail`（按需） | UI 缓存最近 N 条 |
| 导出 | `ExportRow` 迭代器 | 流式，不落内存 |

## 错误处理

- 领域异常基类 `DomainError`；具体：`UnsupportedFormatError`、`CorruptRecordError`、
  `QuerySyntaxError`、`ReassemblyError`。
- 基础设施把 `OSError`/`struct.error` 包装为领域异常，附上下文（offset、record index）。
- 截断记录不抛异常：记录 `skipped_records` 并保留已解析部分。
- UI 用状态栏 + 对话框展示；CLI 以非零码退出并打印原因。

## 扩展点

| 需求 | 扩展方式 |
|------|----------|
| 目录/zip/gz | `FolderCaptureRepository`（同一端口）；记录带来源映射 | 已实现 |
| G 级日志 | `DiskRecordIndexBuilder` + `MmapRecordIndex`，按大小自动切换 | 已实现（侧车缓存/interning 为后续） |
| 支持 pcap / H4 裸流 | 新增 `CaptureRepository` 实现，复用 `Capture`/`RecordIndex`/解码器 |
| 支持 btsnooz | 基础设施增加解压适配器，先解压到临时文件或内存流，再交给 btsnoop reader |
| 新协议层 | 扩展 `ProtocolDecoder` 的层解码表 + `PacketCategory` |
| 新导出格式 | 新增 `ExportPort` 实现 |
| 换 UI | 新增 presentation 适配器；application 用例不变 |

## 为什么不是微内核/插件框架

单机、单人维护、格式边界清晰。过度抽象会让 200 行能解决的解析多出 5 个接口。
DDD 的收益在这里是**协议知识集中**与**可测试**，不是运行时插件化。该取舍见 ADR-0001。
