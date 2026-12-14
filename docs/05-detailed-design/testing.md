# 测试策略

## 原则

- 领域与基础设施逻辑必须能在**没有 tkinter** 的解释器上测试（本机 Homebrew Python 即如此）。
- 不依赖真实手机日志：所有测试语料由 `tests/support/btsnoop_builder.py` 合成，
  字节级可控，便于覆盖边界。
- 真实样例（若下载）只用于人工冒烟/基准，不进入单元测试断言。
- 性能目标用基准脚本量化，结果回填 `performance.md`。

## 测试金字塔

```
        ┌────────────────────────────┐
        │ 手工 GUI 冒烟（清单）        │  少量
        ├────────────────────────────┤
        │ 端到端：selftest / CLI      │  少量
        ├────────────────────────────┤
        │ 集成：reader→index→query→csv │  中量
        ├────────────────────────────┤
        │ 单元：值对象/解码/匹配/池     │  大量
        └────────────────────────────┘
```

## 合成 btsnoop 构造器

`tests/support/btsnoop_builder.py` 提供：

```python
b = BtsnoopBuilder(datalink=1002, version=1)
b.command(ts_us, 0x2006, b"\x01\x02\x03")          # HCI Command
b.event(ts_us, 0x0e, b"\x01\x06\x20\x00")          # Command Complete
b.acl(ts_us, handle=0x40, pb=0b10, direction=TX,
      l2cap=Pdu.att(0x1b, handle=0x0012, value=b"\x01\x02"))
b.raw_record(ts_us, flags=0x03, data=b"\x99...")    # 异常/未知
b.write(path)
```

构造器负责：
- 文件头（big-endian magic/version/datalink）。
- 记录头（original/included/flags/drops/timestamp）。
- HCI 包类型字节与常用 PDU 组装（L2CAP 头、ATT、SMP、信令）。
- 可注入截断、长度不一致、时间戳回退、未知 packet type。

## 单元测试清单

| 模块 | 用例 |
|------|------|
| `values` | Handle 越界、地址格式化/解析、Status 语义、TimeRange 半开区间 |
| `btsnoop.reader` | 合法头、magic 错误、版本 0/2、datalink 1001/1002/未知、空文件、截断记录、included>original、零长度记录 |
| `timestamp` | Unix epoch µs、year-0 µs、边界（1970/2100）、零值、明显未来值、推断标志 |
| `tables` | opcode 拆分、常用命令/事件名、未知码回退 |
| `decoder` | Command 参数、Command Complete/Status、LE Meta、ACL 头、L2CAP 头、ATT 各 opcode、SMP 头、RFCOMM 头 |
| `reassembly` | 单包 PDU、两片、多片、乱序/缺首片、交错 handle、方向隔离 |
| `connections` | LE Connection Complete→Disconnect、handle 复用产生两个 epoch、无地址事件 |
| `shallow` | 分类正确、续片不重复归类、摘要格式与截断 |
| `query_matcher` | 每个键、未知键、AND/OR、大小写、hex/十进制、时间区间、空查询 |
| `text_pool` | 追加/读取、ASCII 忽略大小写查找、跨记录命中、空池 |
| `index` | 数组长度一致、分页切片边界、排序稳定性 |
| `csv` | 表头、转义（逗号/引号/换行）、列选择、UTF-8、取消清理 `.part` |
| `gatt` | 16/128-bit UUID 小端解析、Base UUID 展开、UUID/正则过滤器、特征声明/服务发现/Find Info 解析 |
| `gatt_query` | `att_handle` 精确/范围、`uuid` 精确/正则、`value` 正则、`packet_regex`、组合连接条件 |
| `export_gatt` | `delta_prev_ms`/`delta_prev_group_ms`/`delta_first_ms`/`occurrence`、`gatt_uuid`/`att_value_hex` 列 |
| `folder` | 目录归并/去重/来源读取、zip 成员、bugreport txt、gz、相同文件跳过、无捕获报错 |
| `disk_index` | 磁盘列索引单文件/目录/空捕获/文本查询/详情/导出 |
| `cli` | scan/query/export JSON、时间过滤、offset、退出码 2/3、--version |
| `layering` | AST 扫描：domain 无 UI/IO import；application 无 tkinter/infrastructure |

## 集成测试

`tests/test_end_to_end.py`：
1. 用构造器生成连接 + 命令 + ATT 长写 + 断开的 capture。
2. `OpenCapture` → 断言 header/统计/连接 epoch。
3. `QueryRecords("att")` → 断言数量、handle。
4. `GetRecordDetail` 对跨 2 片的 ATT 长写 → 断言重组范围与字段。
5. `ExportRecords(FILTERED)` → 读回 CSV，比对表头与摘要。
6. H1 capture（无类型字节）→ 查询 ATT 成功。

`tests/test_btsnooz.py`：v1/v2 解压、repository 自动识别、bugreport base64 提取。

当前规模：16 个测试文件、109 个用例，Python 3.9.6 与 3.14.7 均通过。

打包冒烟：
```bash
python3 tools/build_dist.py
python3 dist/hci_snoop_studio.pyz selftest
python3 dist/hci_snoop_studio.pyz info samples/demo.btsnoop --json
python3 dist/hci_snoop_studio.pyz query samples/demo.btsnoop -q "uuid:2a4d" --json
```
`python -O -m hci_analyzer selftest` 也通过（selftest 不用 assert）。

## 手工 GUI 冒烟清单

- [ ] 打开 10 MB / 100 万条合成日志，进度条推进，UI 可拖动窗口。
- [ ] 索引完成后首页 < 100 ms 出现；翻页/跳页正常；页大小切换。
- [ ] 搜索 `att`、`opcode:0x2006`、`status!=0`、非法 `foo:bar` 的提示。
- [ ] 多选类别 + 方向 + 连接组合筛选，结果数一致。
- [ ] 选中 ATT 长写续片，详情显示完整重组与分片范围。
- [ ] 高级筛选 `ATT Handle=0x0014` 得到 4 条 HID 通知；`GATT UUID=2a4d` 得到特征声明。
- [ ] 导出 `att_handle:0x0014`，CSV 的 `delta_prev_group_ms` 为相邻通知间隔。
- [ ] “打开文件夹…”选择含多个 btsnoop 的目录，状态栏出现合并/去重 notes。
- [ ] 时间行填 `+0.055s`/`+0.065s`，只显示 60ms 那条通知。
- [ ] 分析 → 问题摘要，双击错误项按 status 过滤。
- [ ] 保存查询 → 清空 → 从“已保存查询”恢复，结果一致。
- [ ] 导出当前筛选 1 万行，Excel/Numbers 打开无乱码、无错列。
- [ ] 导出中取消，目标目录不残留 `.part`。
- [ ] 关闭窗口时索引/导出线程能及时退出（进程不挂起）。
- [ ] 非 btsnoop 文件、空文件、截断文件各打开一次，提示合理。

## 性能基准

`tools/bench_index.py`：
- 生成 N=100k/500k/1M 条合成记录（混合 Command/Event/ACL）。
- 计时：扫描+索引、`QueryRecords`（结构化/文本）、首页渲染数据准备、CSV 导出。
- 输出文本：索引 records/s、各查询耗时、1000 行页、详情 200 次、CSV 行/s、
  峰值 RSS（`resource.getrusage`，macOS 单位换算）。
- 结果已回填 `docs/05-detailed-design/performance.md`。

## 运行方式

```bash
# 无 tkinter 的解释器也可跑全部非 GUI 测试
python3 -m unittest discover -s tests -v
/usr/bin/python3 -m unittest discover -s tests -v

# 端到端冒烟（不需要 GUI）
/usr/bin/python3 -m hci_analyzer selftest

# GUI 冒烟（需要带 tkinter 的解释器与桌面会话）
/usr/bin/python3 tools/gui_smoke.py
```

CI（若后续接入）：矩阵 Python 3.9 + 3.14；GUI 测试仅做 import 检查与 controller 单测。
