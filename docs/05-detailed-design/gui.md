# GUI 设计

## 原则

1. **UI 线程只渲染**：索引、查询、导出、深搜索全部在 worker 线程；跨线程只传消息。
2. **数据与视图分离**：筛选控件编译成 `LogQuery`；表格只消费 `RecordPage` DTO。
3. **失败可见**：解析截断、未知包类型、时间戳推断都显示在状态栏/详情，不静默。
4. **键盘优先**：打开 Cmd+O、搜索 Cmd+F、导出 Cmd+E、翻页 PageUp/PageDown、详情 Cmd+D。

## 布局（1200×800 起）

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ [打开…] [文件夹…] [导出 CSV] │ 搜索: [____________] [深度] │ 类别 ▾ │ 方向 ▾ │ 连接 ▾ │
│ ATT Handle: [____] GATT UUID: [____] 值正则: [____] 报文正则: [____] 示例 ▾ │
│ 时间范围: 从 [____________] 到 [____________]  例: +1.5s / @1700000000 / ISO │
├─────────────────────────────────────────────────────────────────────────────┤
│ 文件: btsnoop_hci.log  1,234,567 条  2026-12-14 10:00:00.123 → 10:42:11.004 │
│ 类别分布: Command 12% · Event 18% · ATT 31% · SMP 2% · ACL 37%   错误 42 条 │
├───────────────────────────────────────────────┬─────────────────────────────┤
│ #     时间            Δms   方向  类别  摘要    │ 详情                        │
│ 10231 10:00:01.234   0.0   TX    ATT   Write…  │ ┌ HCI ───────────────────┐ │
│ 10232 10:00:01.240   6.0   RX    ATT   Rsp…    │ │ ▸ ACL handle=0x0040     │ │
│ ...                                            │ │   ▸ L2CAP cid=0x0004    │ │
│                                                │ │     ▸ ATT Write Request │ │
│                                                │ │       handle=0x0012     │ │
│                                                │ └─────────────────────────┘ │
│                                                │ [Hex] [Raw]                 │
├───────────────────────────────────────────────┴─────────────────────────────┤
│ ◀◀ ◀ 第 11 / 1235 页 ▶ ▶▶   每页 [1000▾]  命中 1,234,567 条  用时 120 ms     │
├─────────────────────────────────────────────────────────────────────────────┤
│ 状态: 索引完成（14.2 s） · 时间戳: Unix epoch（推断） · 跳过 3 条截断记录     │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 区域职责

| 区域 | 控件 | 行为 |
|------|------|------|
| 工具栏 | 打开文件/打开文件夹/导出；搜索（防抖 250 ms）；深度；类别多选；方向；连接 | 变更 → 重编译 `LogQuery` → 触发查询；新查询取消旧查询 |
| 高级筛选行 | `ATT Handle`、`GATT UUID`、`值正则`、`报文正则`、`示例` 菜单 | 与搜索框 token 等价；示例可一键填入 `uuid:1812` / `uuid:2a4d` / `att_handle:0x001b` |
| 概览条 | `ttk.Label` | 文件信息、类别占比、错误数；点击类别等价于筛选 |
| 记录表 | `ttk.Treeview`（show=headings）+ 两个滚动条 | 列：`# / 文件 / 时间 / Δms / 方向 / 类型 / 类别 / 摘要 / Conn / ATT / Status / 长度`；截断行黄色；多选 |
| 详情 | `ttk.Panedwindow` 右侧；`ttk.Treeview` 树 + `tk.Text` hex | 选中行后 150 ms 防抖加载；缓存最近 20 条 |
| 分页栏 | 按钮 + Spinbox/Combobox | 首/上/下/尾；页码输入跳转；页大小变更回到第 1 页 |
| 状态栏 | `ttk.Label` + `ttk.Progressbar` | 长任务进度；可取消时显示「取消」按钮；错误摘要 |

## 线程模型

```
Tk main loop ──after(50ms)──▶ drain(queue) ──▶ update widgets
      │
      └── submit(task) ──▶ ThreadPoolExecutor(max_workers=1) ──▶ queue.put(msg)
```

- 单 worker 串行执行，避免「索引未完成又发起查询」的竞态。
- 任务消息类型：
  - `Progress(stage, processed, total, elapsed)`
  - `Result(stage, payload)`
  - `Error(stage, message, detail)`
  - `Cancelled(stage)`
- 任务对象带 `threading.Event`，UI 的「取消」置位；worker 每 N 条检查。
- 索引完成前禁用搜索/翻页/导出（或允许浏览已解析部分？v1 禁用，保持一致性）。
- 关闭窗口时：置位所有取消事件，`executor.shutdown(wait=False)`；daemon 线程不阻止退出。

## 交互细节

### 打开

1. `filedialog.askopenfilename`，记录上次目录（`settings.json`）。
2. 立即显示「索引中…」+ 不确定进度条；文件头解析成功后显示总数估计。
3. 索引完成 → 填充首页、统计、连接列表；状态栏显示耗时与时间戳约定。

### 搜索与筛选

- 文本变化 250 ms 防抖；回车立即执行。
- 查询期间保留旧结果，完成后原子替换，避免闪烁。
- 命中 0 条显示空状态提示（建议放宽条件），不清空统计。
- 查询语法错误：搜索框变红 + 气泡/状态栏提示具体 token。

### 选择与详情

- 单击选中 → 150 ms 后加载详情（避免快速滚动时疯狂解码）。
- 多选时详情显示最后选中项；导出可用多选集合。
- 详情树节点可折叠；hex 区只读，右键「复制 hex」/「复制原始字节」。
- 详情解码在 worker 执行（大 payload 的 SDP 可能慢）；先显示头部与 hex，树随后填充。

### 菜单与团队协作

- 文件：打开文件/文件夹、最近打开（最多 10 条）、导出、关闭。
- 查询：查询语法/帮助（F1）、保存当前查询…、已保存查询（JSON 持久化完整筛选状态）。
- 分析：问题摘要（错误 Top + 截断计数，双击按 status 过滤；“只看截断记录”）。
- 高级筛选行“示例”菜单：HID 服务 `1812` / Report `2a4d` / ATT handle / ATT 错误 /
  SMP / GATT 发现 / 清空。
- 打开新文件会清空筛选控件；搜索框输入防抖 250 ms；语法错误标红并显示建议。

### 导出

独立对话框（`Toplevel`，模态）：
- 范围：全部 / 当前筛选 / 选中（无选中时禁用）。
- 列：复选框列表（默认含连接 handle、ATT handle、摘要、`delta_prev_group_ms`；
  可选 `gatt_uuid`、`att_value_hex`、`delta_prev_ms`、`delta_first_ms`、`occurrence`）。
- 时间：UTC / 本地 / 相对 ms。
- raw hex：默认关闭，提示「体积可能增大 5–10 倍」。
- 路径：`filedialog.asksaveasfilename`，默认 `btsnoop_export_YYYYmmdd_HHMMSS.csv`。
- 开始后显示进度与取消；完成弹窗显示路径、行数、大小、耗时，可「在 Finder 中显示」
  （`subprocess` 调用 `open -R`，仅 macOS；其他平台打开目录）。

### 键盘

| 快捷键 | 动作 |
|--------|------|
| Cmd/Ctrl+O | 打开 |
| Cmd/Ctrl+F | 聚焦搜索框 |
| Cmd/Ctrl+E | 导出 |
| PageUp/PageDown | 上/下一页 |
| Home/End | 首/尾页 |
| Cmd/Ctrl+C | 复制选中行摘要（详情焦点时复制 hex） |

## 视觉主题（Aurora，`presentation/gui/theme.py`）

统一设计系统，纯 `ttk` + `tk.Canvas`，不引入任何 UI 包：

- **基础**：`clam` 主题 + 集中式 `Palette`；页面背景 `#f3f5fa`、卡片 `#ffffff`、
  边框 `#dfe5ef`、正文 `#1e293b`、次要文字 `#64748b`、强调色靛蓝 `#4f46e5`。
- **字体**：UI 优先 `SF Pro Text` → `Helvetica Neue` → `Segoe UI` → `Arial`；
  等宽 `SF Mono`/`Menlo`/`Consolas`，通过 `tkfont.families()` 探测并配置
  `TkDefaultFont/TkTextFont/TkHeadingFont/TkMenuFont`。
- **品牌头部**：全宽 `Canvas` 绘制 `#0f172a → #312e81` 渐变，白色 20pt 标题 +
  副标题 + 右侧“离线 · 纯 Python 标准库 · DDD”。
- **卡片布局**：操作栏（主按钮 Accent + 次按钮 + 搜索框）、筛选卡片（基础行 /
  GATT·HID 行 / 时间行）、摘要条、记录卡片、详情卡片、状态栏，均为 1px 边框卡片。
- **控件样式**：圆润的 `Accent.TButton`（白字靛蓝）、`Card.TButton`、`Ghost.TButton`、
  `Pager.TButton`；输入框/下拉框聚焦时边框变强调色；Notebook 选中标签白底 + 靛蓝文字；
  细滚动条；8px 进度条（空闲隐藏，仅任务时出现）。
- **表格**：表头浅灰紫 `#eef2f8` + 小号粗体；行高由字体行距 + 10 计算；类别浅色底：
  Command `#eef2ff` / Event `#ecfdf5` / ATT `#fff7ed` / SMP `#f5f3ff` /
  L2CAP `#ecfeff` / RFCOMM `#fdf2f8` / SDP `#f0fdf4` / Other `#f8fafc` /
  SCO `#f1f5f9` / ISO `#f5f3ff` / Vendor `#fffbeb` / Unknown `#fef2f2`；
  选中行靛蓝底白字；截断行浅黄、错误状态红字。
- **详情面板**：解码树层节点为靛蓝粗体；Hex 使用深色终端面板（`#0f172a` 底、
  `#dbe4f0` 等宽字），与浅色主体形成对比。
- **兼容**：Tk 8.5 与 Tk 9.x 均通过 gui_smoke；高 DPI 不手动 `tk scaling`。

## 空状态与错误

| 场景 | 展示 |
|------|------|
| 未打开文件 | 居中提示「打开 btsnoop_hci.log 开始」+ 打开按钮 |
| 非 btsnoop | 对话框：magic 不匹配，列出可能是 pcap/H4/文本的原因 |
| datalink 不支持 | 明确显示 datalink 值，提示 v1 仅支持 1001/1002 |
| 截断记录 | 状态栏黄色「跳过 N 条截断记录」，仍可浏览 |
| 时间戳异常 | 状态栏「时间戳: year-0（推断）」或「Unix epoch（推测）」 |
| 查询无结果 | 表格区提示 + 「清除筛选」按钮 |
| 导出失败 | 对话框显示 OSError 原因；半成品已删除 |

## 可测试性

- GUI 逻辑抽到 `presentation/gui/controller.py`（无 Tk 依赖的选择/分页状态机），
  可用单测覆盖：页码边界、筛选合并、选择→导出范围。
- Tk 控件只做绑定；不在控件回调里写业务分支。
- `python -m hci_analyzer selftest` 不启动 GUI，覆盖领域到导出的链路。
