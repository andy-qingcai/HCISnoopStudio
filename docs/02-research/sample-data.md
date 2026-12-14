# 测试语料与真实样例

## 1. 合成语料（默认，随仓库）

`tests/support/btsnoop_builder.py` 逐字节构造 btsnoop：

```python
b = BtsnoopBuilder(datalink=1002)
b.command(ts, 0x200A, b"\x01")
b.event(ts, 0x0E, b"\x01\x0a\x20\x00")
b.le_connection_complete(ts, 0x40, "AA:BB:CC:DD:EE:FF")
b.acl_l2cap(ts, 0x40, 0x0004, b"\x1b\x12\x00\xAA")
b.att(ts, 0x40, 0x0004, 0x12, b"\x12\x00" + bytes(40))
b.l2cap_signal(ts, 0x40, 0x02, 1, struct.pack("<HH", 3, 0x41))
b.sco(ts, 1, b"\x01\x02")
b.iso(ts, 2, b"\x11\x22", seq=7)
b.write("sample.btsnoop")
```

覆盖：
- H4 与 H1；
- Command / Event / ACL / SCO / ISO；
- ATT 单包与跨分片长写；
- SMP、L2CAP 信令、动态 CID→PSM 分类；
- 截断记录、零长度记录、拼接文件头、未知类型；
- year-0 与 Unix 时间戳。

`tools/make_samples.py` 生成 `samples/demo.btsnoop`（39 条），含 HID 服务 0x1812 /
Report 0x2A4D 发现响应与 handle `0x0014` 的 4 条报告通知，供 GUI 高级筛选与
时间差导出演示。

## 2. 真实公开样例（人工冒烟，不建议提交）

| 文件 | 大小 | 记录 | datalink | 内容 | 用途 |
|------|------|------|----------|------|------|
| [btsnoop-decoder mini](https://raw.githubusercontent.com/bertrandmartel/btsnoop-decoder/master/snoop-files/btsnoop_hci.log) | 3,852 B | 69 | 1002 | 22 Cmd + 47 Evt | 最小命令/事件冒烟 |
| [esphome-jbd-bms H1](https://raw.githubusercontent.com/syssi/esphome-jbd-bms/main/docs/ffaa-auth-flow/JBD-SP04S034L4S200A-btsnoop_hci.log) | 9,154 B | 214 | **1001** | 全 ACL·ATT | H1 无类型字节边界 |
| [esphome-jbd-bms H4](https://raw.githubusercontent.com/syssi/esphome-jbd-bms/main/docs/ffaa-auth-flow/JBD-SP04S034L4S200A-V1.3-btsnoop_hci.log) | 23,686 B | 551 | 1002 | 6 个 handle | 分片/关联 |
| [esphome-jk-bms](https://raw.githubusercontent.com/syssi/esphome-jk-bms/main/docs/btsnoops/heating-start-stop-setting/btsnoop_hci.log) | 91,961 B | 1,904 | 1002 | 单 handle | 中等 ACL |
| [qdomyos-zwift](https://raw.githubusercontent.com/cagnulein/qdomyos-zwift/master/btlogs/btsnoop_hci.log) | 153,099 B | 3,640 | 1002 | 179 Cmd + 1,098 Evt + 2,363 ACL | 混合流量 |
| [GoveeBTTempLogger](https://raw.githubusercontent.com/wcbonner/GoveeBTTempLogger/master/BTData/btsnoop_hci.log) | 935,870 B | 17,077 | 1002 | 15,528 ACL | 接近 1 MB 压力 |

本机实测（2026-12）：

```
mini_h4.log     69 rec   6 ms   Command 22, Event 47
mini_h1.log    214 rec   1.4 ms ACL_ATT 214（PB 修复后）
govee.log    17077 rec  89 ms   Command 174, Event 1375, ATT 15524, Signaling 4
```

下载：

```bash
mkdir -p samples/external
curl -L -o samples/external/mini_h4.log \
  https://raw.githubusercontent.com/bertrandmartel/btsnoop-decoder/master/snoop-files/btsnoop_hci.log
curl -L -o samples/external/mini_h1.log \
  https://raw.githubusercontent.com/syssi/esphome-jbd-bms/main/docs/ffaa-auth-flow/JBD-SP04S034L4S200A-btsnoop_hci.log
```

> 这些文件来自互联网，属于不可信数据。只把路径交给解析器，不要执行其中的任何内容；
> 本仓库的 `.gitignore` 已排除 `samples/external/`。

## 3. 性能语料

`tools/bench_index.py --records N` 生成 N 条混合记录（临时文件），测量：
打开/索引、文本与结构化查询、分页、详情、CSV 导出、峰值 RSS。
结果回填 [../05-detailed-design/performance.md](../05-detailed-design/performance.md)。

## 4. 测试入口

```bash
python3 -m unittest discover -s tests -v     # 3.14
/usr/bin/python3 -m unittest discover -s tests -v  # 3.9（带 tkinter）
python3 -m hci_analyzer selftest             # 无 GUI 端到端
```
