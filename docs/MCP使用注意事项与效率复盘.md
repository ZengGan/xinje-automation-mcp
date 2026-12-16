# MCP 使用注意事项与效率复盘（自动盖筒项目）

> 编写日期：2026-12-15
> 适用工程：`自动盖筒.xdp`（信捷 XD5-60T6 + XD-E16YR）
> 工具：`xinje-automation-mcp`（`xdp_*` 14 个工具，XDPPro 3.8.2 无界面引擎）
> 目的：记录本项目的耗时原因、MCP 不完善点、规避方法，以及后续对 MCP 的改进清单。

---

## 1. 复盘结论（为什么慢）

**主因不是模型单点能力，也不是 MCP 单点慢，而是“固定启动成本 × 碎片化验证 × 反复试探架构”三者叠加。**

| 因素 | 实测/事实 | 影响 |
|---|---|---|
| MCP 每次 `cli` 调用都重新启动引擎 | 单次调用固定开销约 8~11 s：`xdp_doctor` 7.8 s、`xdp_list_models` 7.9 s、`xdp_compile_project` 10.9 s、`xdp_read_ladder_il` 10.7 s | 每次探针都在付“启动税” |
| 探针碎片化 | 16:40~20:15 约 3.5 小时都在做 POU 可行性验证；每个点复制一个 `.xdp` 单独编译；累计 235 个 `.xdp` 副本、约 150 份 MCP 调用结果、大量一次性脚本 | 编译次数多，但主线工程没有推进 |
| 架构路线反复 | 先判定“只能纯梯形图”→发现 ST POU 可用→再试全局 FB 实例→再试 C POU 直接调 `__A_DRVI/__A_STOP`；每条分支都重新开工程验证 | 后段明显是低价值探索，应该提前止损 |
| 验证未批处理化 | 一次只改一个点、调一次 MCP、回读一次、再改 | 固定开销被放大 |
| 任务本身复杂 | SOP 20 处矛盾/缺失（M2001 冲突、两套产量地址、无原点开关、12/13 感应点、无工艺动作表）需分析并写成文档 | 合理成本，但应与“探针开销”分开看待 |
| 中途需求变更 | 在 V1.0 纯梯形图已交付后追加“POU 封装”要求（SOP [P27]） | 带来一次架构重构，属必要工作量 |

### 1.1 关键时间线

| 时间 | 内容 |
|---|---|
| 14:56 ~ 15:53 | 解包 SOP/BOM/参考程序、MCP 工具链摸底 |
| 15:53 ~ 16:37 | 完成并交付 V1.0 纯梯形图框架（741 行 IL，14 GROUP，57 标题行，212 条注释，编译通过） |
| 16:40 ~ 20:15 | POU 可行性验证（ST/C POU、全局 FB、STL 调用、运动 API）；结论已明确，但未写入主工程 |

### 1.2 已确认的正确 POU 技术路线（不必再探）

1. **逻辑功能块**：用 ST Function POU（`xdp_upsert_st_pou`，`pouType="Function"`），由 MAIN 梯形图 `LD SM0 / POU名()` 调用。
2. **定时/边沿**：在全局变量表声明 `TMR_FB` / `R_TRIG` / `F_TRIG` 实例（`xdp_upsert_global_vars`，类型直接写 FB 名），在 ST 中以命名参数调用：
   - `tmX(Enable := 条件, Circle := 时间, TimeBase := 100, QStatus => Mxx);`
   - `rX(Clk := 信号, Q => Mxx);` / `fX(Clk := 信号, Q => Mxx);`
   - 需要读阶梯图定时器时可在 ST 中直接读 `T6`；也可把 FB 的 `QStatus` 输出到 `T6`（实测可编译）。
3. **运动指令**（DRVI/DRVA/ZRN/STOP）留在 MAIN 梯形图；ST 不支持这些指令。
4. **STL**：可由 MAIN 梯形图保留 `STL Sxx ... STLE`，在步内 `LD SM0 / 步POU()` 调用 ST POU；步条件判断可在 ST POU 中写 `S11 := TRUE;`。
5. **禁止**：C POU 直接调 `__A_DRVI/__A_STOP`（头文件参数为指针/返回值状态，实测 lvalue/溢出问题多，不适合作为交付路线）；ST 内写 `TMR`/`LD/OUT/SET/RST/INC/DINC/DRVI/STOP`（`找不到 POU`）。

---

## 2. MCP 使用注意事项（踩过的坑）

### 2.1 写入顺序（必须遵守）

MCP 的写入类工具会重写工程内部对象并保存 `.xdp`，副作用不同：

| 操作 | 会保留 MAIN | 会保留注释 | 会保留行注释(type25) | 会保留 `ModuleData` |
|---|---|---|---|---|
| `xdp_write_ladder_il` | 覆盖 | 保留软元件注释 | **清除** | 清除 |
| `xdp_upsert_st_pou` / `xdp_upsert_c_pou` | 保留 | 保留 | 保留 | 清除 |
| `xdp_upsert_global_vars` | 保留 | 保留 | 保留 | 清除 |
| `xdp_set_comments` | 保留 | 写入 | 保留 | 保留/可能重写 |
| `xdp_compile_project`（只读） | — | — | — | — |

**推荐顺序**：
1. 建/改工程 →
2. 写 POU（ST/C）→
3. 写全局变量（FB 实例/日期映射）→
4. 写 MAIN 梯形图 IL →
5. 写软元件注释 →
6. **注入 GROUP/步进行注释（type-25）** →
7. 只读编译 + 回读校验 →
8. 最后在 XDPPro 里配置扩展模块/脉冲参数（`ModuleData`）。

### 2.2 行注释/标题注释

- `xdp_write_ladder_il` 不识别 `;注释` 行，`;` 开头的行会被丢弃/报错。
- 现有绕行：`_work/build/inject_rows.py` 直接改 `.xdp` 压缩包内 `plc1/ladmodules.xmd` 与 `plc1/ladnodes_instlist.xmd` 的 `CompressLadNodes` / `CompressLines`，在目标行前插入 `行号:0,0,25,;文本,`。
- 行号不能凭 IL 行号猜：写入 ladder 会把 `LD+OUT` 等折叠成更少行，必须先 `xdp_read_ladder_il` 回读节点映射，再注入（`build_all.py` 的 `title_rows()` 已实现）。
- 注入后**不能再调用任何 MCP 写入工具**，否则 type-25 行会被清掉。

### 2.3 地址与指令限制

- `xdp_write_ladder_il` 中：
  - 全局变量符号名不能直接当操作数（如 `LD<> g_Day g_DayBackup`、`MOV g_Day HD33` 报 `ParamErr`）；请在 IL 中使用实际地址 `HD32/HD33`，符号名只给 HMI/全局表用。
  - `MOV K1 HM3` 报 `EleOpSignErr`，位地址请用 `SET/RST HM3`。
  - `TMR` 前必须有条件行（如 `LD SM0` 或 `LD X2 AND ...`），否则拓扑检查失败。
  - `TMR T0 K50` 会被自动补成 `TMR T0 K50 K100`（100 ms 基准）。
  - 复杂混合边沿/OR/ANB 可能报 `ErrLadderToIlTopology`，拆成简单梯级；`ORB` 在简单形式可用。
  - POU 调用写 `Name()`（裸名也可被自动归一化）；`CALL` 不支持。
- 延时/定时器：ST POU 内不能写 `TMR T5 K30 K100`，需用全局 `TMR_FB` 实例；计时单位为 0.1 s（`TimeBase := 100`）。
- ST 的 `Set`/`Rst`/`Inc` 等指令不可用；赋值 `M0 := TRUE`、`HD2010 := HD2010 + 1` 可用。
- ST 支持 `ZRST(M0, M60)`、`ZRST(Y20,Y27)`、`ZRST(Y10000,Y10017)`、`ZRST(HD2030,HD2034)` 函数形式。
- 直接访问扩展 Y：`Y10000`~`Y10017` 在 ST 中可用（编译为 `__Y+64/72/79`）；Y100/Y1000 等不存在。
- `DINT#HD2010` 为 32 位访问；`HD2011` 等按偶数对齐；`HSD0/HSD4` 为 32 位脉冲累计。
- `xdp_upsert_global_vars` 直接写 `{"name":"tmX","type":"TMR_FB"}` 可自动分配匿名的 `D35004...` 地址区间；同时保留 `Year/Month/Day/DayBackup` 等 `AT &HD30` 映射变量（`replaceAll=false` 合并）。

### 2.4 CLI 调用与编码

- 每次 `cli` 都是新进程，引擎启动约 8 秒；多步操作请用 **`cli batch`（本次新增）** 或常驻 `serve`。
- PowerShell 中传中文路径/JSON 容易踩引号与编码坑：**统一用 Python 生成 UTF-8（无 BOM）的 JSON 文件**，再用 `@文件` 传参。
- 读 MCP 输出若带 BOM，用 `encoding='utf-8-sig'`。
- 路径参数用绝对路径；在 Python `subprocess` 中 `'@' + str(Path.resolve())`，不要直接拼 `Path`（会 TypeError）。
- `xdp_inspect_project` / `xdp_read_ladder_il` 输出较大，建议重定向到文件后再用 Python 解析，不要全部打印到上下文。

### 2.5 工程/机型

- BOM 写 `XD5-60T6-E`，MCP/XDPPro 内部型号为 `XD5-60T6`；扩展模块 `XD-E16YR` 在模块库中对应 `E16Y`（ID=3），需要在 XDPPro GUI 的“PLC 配置 / IO 配置”里添加并保存（MCP 当前无模块组态工具）。
- 参考工程 `自动运领0804最新版.xdp` 的 `Motor0~7` 是 LAD Function POU（内部为编译后的 C/asm），不能直接读 IL 照抄；其 Y24/Y27/Y10000 等用法与本机地址定义冲突，只能参考模式。
- 编译校验：`xdp_compile_project` 返回 `ok`、`ladderCheck:"OK"`、`gvtRuleErrors:[]`、`pouResults[*].compileSuccess:true`，仍建议再 `xdp_read_ladder_il` 确认回读行一致、注释已注入；离线编译通过≠硬件在线验证。

---

## 3. 如何避免浪费时间（工作方式约定）

1. **一条路线先定性再动手**：每个候选架构（ST / C / 全局 FB / STL）最多 10 分钟、2 个探针；能编译即停，立即转入实现，不反复换工程试。
2. **一次批处理一个交付物**：把“写 POU + 写 GV + 写 MAIN + 注释 + 编译 + 回读”合成一个脚本一次跑完，失败看完整错误集中修；**禁止**“改一个点、调一次 cli”的碎片循环。
3. **一个探针只建一个 lab 工程**：固定 `_work/pou/lab.xdp`（需要时备份一次），不每次复制新 `.xdp`；定期清理测试副本。
4. **先读文档/错误码，再决定是否深挖**：例如手册未公开的 C 运动 API（`__A_DRVI`）直接标记“不支持/不采用”，不翻头文件硬试。
5. **统一工具脚本**：所有 MCP 调用走 `_work/build/xdp_client.py`（支持 batch/单步，Python 封装、UTF-8 路径、自动存结果）。PowerShell 不直接嵌长 JSON/中文。
6. **上下文预算**：大文件局部读（grep/offset/limit）；只把必要字段打印出来；测试结果落盘后按需解析。
7. **阻塞项前置**：涉及工艺动作、感应点数量、回零方式、极性、停止语义等需求问题，尽早一次性列给用户，不等代码写完再返工。
8. **控制范围**：先交付可编译框架（V1.0 已达成），POU 重构按已确认路线一次实现；不在中途开新探索分支。

---

## 4. MCP 不完善点与后续修改清单

### 4.1 本次已直接修改

- **`xinje-xdppro-mcp cli batch`**（`src/XinjeXdp.McpServer/Program.cs`）
  - 一次调用启动一个常驻 `WorkerClient`，顺序执行多个工具；避免每步 8~11 s 引擎启动。
  - 输入：`[{ "tool": "xdp_...", "args": { ... } }, ...]` 或 `{ "calls": [...] }`；支持 `@文件`、`--stop-on-error`、`--pretty`。
  - 输出：`{ ok, total, succeeded, failed, elapsedMs, results:[{ tool, ok, elapsedMs, result }] }`。
  - 实测：`doctor + inspect + compile` 三次调用共 **12.7 s**（其中首调 7.6 s 启动，后续 2.7 s/2.4 s）；拆成三次独立 CLI 约 26 s，且调用越多收益越大。
  - 构建：`dotnet build src\XinjeXdp.McpServer\XinjeXdp.McpServer.csproj -c Release --no-restore` 通过。

### 4.2 待后续修改（按优先级）

**P0（直接影响工程可用性）**
1. **原生行注释/标题写入**：让 `xdp_write_ladder_il` / `xdp_build_project` 支持 `rowComments`（行号→文本）或 IL `;` 注释节点并保留 type-25 行，替代 ZIP 注入脚本。
2. **暴露“保留模块组态”的写入能力**：写 POU/IL/GV 时不丢 `ModuleData`，或提供 `xdp_set_module_config`（至少支持 XD-E16YR/E16Y 槽位）。
3. **统一写入顺序/事务**：提供 `xdp_apply_changes` 一次完成 POU/GV/IL/comments/行注释，减少“写 A 清 B”的隐性顺序问题。
4. **更清晰的 IL 校验诊断**：`EleOpSignErr`/`ParamErr`/`ErrLadderToIlTopology` 给出具体行号、操作数、冲突原因与修复建议；文档中补全非法/合法指令示例。

**P1（ST/POU 能力）**
5. **ST 中提供定时/边沿标准写法**：支持 `TON`/`TMR_FB` 实例声明（函数内 VAR）或内置 `Timer(...)` 助手，避免每个项目手工往 GV 表塞 FB 实例；`QStatus` 可直接输出到 `T` 地址的约束写入文档。
6. **ST 运动辅助**：要么提供受支持的 `DRVI/DRVA/ZRN/STOP` ST 语法（转 C 安全封装），要么明确文档化“运动仅留 MAIN 梯形图”，并提供标准运动模板（如 MotorPOU 的 LAD 生成）。
7. **POU 间调用/编译顺序**：`xdp_build_project` 的 `stPous` 已先预注册再编译，建议在输出里给出依赖图与失败 POU 的完整 C 源码定位。
8. **全局变量表可写回 comments**：当前 `xdp_inspect_project` 的 `stCode` 与变量列表存在注释错位现象（`rStartBtn` 注释被显示为“复位长按定时器”），需修正字段映射。

**P2（体验与健壮性）**
9. **CLI 增加 `--json-out <file>`、`--quiet`**，避免大 JSON 只走 stdout；`serve` 模式下增加请求取消/超时配置（当前单次 120 s 硬编码）。
10. **增加 `xdp_diff_project` / `xdp_validate_project`**：输出变更摘要、未保存风险、与上次快照的差异。
11. **支持批量多工程/多任务**：`cli batch` 支持按 `projectPath` 分组复用已打开工程；目前每次调用仍重新读取/解析，但已复用 worker 进程。
12. **参考工程兼容诊断**：`ladderCheck:"AllLadNodesCheck"` 需给出具体节点，不要把合法工程误报为不通过。
13. **包内版本化/自检**：`xdp_doctor` 增加对 STToC/ARM GCC 版本的记录；字段反射较脆（混淆名依赖特定 XDPPro 版本），需在启动时校验版本并给出兼容提示。
14. **文档与技能沉淀**：将本文件 §2/§4 纳入 MCP 仓库 README/SKILL，新增“常见错误与修复”表（`ParamErr`、`EleOpSignErr`、`ErrLadderToIlTopology`、`Cannot find POU` 等）。

---

## 5. MCP 问题登记表（后续修改 MCP 用）

每次在实际工程中碰到 MCP 的问题，按下面格式追加一行（编号递增，状态：待修/已修/已规避/不修）：

| 编号 | 日期 | 现象/触发 | 复现要点 | 影响 | 临时规避 | 建议修复 | 状态 |
|---|---|---|---|---|---|---|---|
| MCP-001 | 2026-12-15 | 单次 `cli <tool>` 固定 8~11 s | 连续调用 doctor/compile/readback 测耗时 | 验证碎片化时极慢 | 用 `cli batch` 或常驻 `serve` | 批量/常驻客户端（**已实现 `cli batch`**） | 已修 |
| MCP-002 | 2026-12-15 | `xdp_write_ladder_il` 丢弃 `;` 行注释，写 POU/GV/IL 清 `ModuleData` | 写 IL 后 type-25 行丢失；组态丢失 | 注释需 ZIP 注入；扩展模块需 GUI 重配 | 先写全部 MCP 内容→最后注入 type-25→GUI 组态 | 原生行注释参数 + 保留 ModuleData / 组态工具 | 待修 |
| MCP-003 | 2026-12-15 | 无 LAD Function POU 创建/编辑工具 | 只能 ST/C POU；参考程序 Motor0~7 为 LAD POU 无法照抄 | 运动逻辑只能留 MAIN 梯形图 | 运动段留 MAIN；逻辑用 ST POU | 补 LAD POU 写入 API | 待修 |
| MCP-004 | 2026-12-15 | ST 不支持 TMR/LD/OUT/SET/RST/INC/DINC/DRVI/STOP；无函数内定时器/边沿声明 | `TMR T5 K30 K100`→找不到 POU；`T0 := 15` 类型错 | 定时/边沿需全局 `TMR_FB`/`R_TRIG`/`F_TRIG` 实例 | GV 表声明 FB 实例，ST 命名参数调用 | ST 数学/定时内置助手或文档化标准写法 | 待修 |
| MCP-005 | 2026-12-15 | IL `MOV K1 HM3`→`EleOpSignErr`；全局符号名作 IL 操作数→`ParamErr` | 写 IL 时直接报错 | 需改用 SET/RST 与 HD 地址 | 位用 SET/RST，符号名只给 HMI | 错误信息给出行号/操作数/替代写法 | 待修 |
| MCP-006 | 2026-12-15 | `xdp_upsert_global_vars` 写 FB 实例后 `xdp_inspect_project` 的注释错位（`rStartBtn` 显示“复位长按定时器”） | 追加 FB 实例后 inspect | 文档/回读信息不可靠 | 以 `stCode` 与 `anonMapAddress` 为准 | 修正 comment 字段映射 | 待修 |
| MCP-007 | 2026-12-15 | C POU 调 `__A_DRVI/__A_STOP` 指针参数难用（lvalue/溢出）且非公开接口 | 按 `classicalInst.h` 声明强写 | 易误判“C POU 可做运动” | 明确不采用，运动留 MAIN 梯形图 | 文档/README 标注不支持并给替代模板 | 已规避 |
| MCP-008 | 2026-12-15 | `xdp_compile_project` 对参考工程报 `AllLadNodesCheck` 等模糊结果 | 对 `自动运领0804最新版.xdp` 编译 | 难以判断是节点问题还是语义问题 | 以自建工程 `ladderCheck:"OK"` 为准 | 输出具体问题节点/原因 | 待修 |
| MCP-009 | 2026-12-15 | 无扩展模块组态工具（XD-E16YR/E16Y 槽位） | 需在 XDPPro GUI “PLC 配置/IO 配置”添加 | 自动化流程断点 | 人工 GUI 配置一次后不重写 | `xdp_set_module_config` 类工具 | 待修 |
| MCP-010 | 2026-12-15 | `cli` 输出大 JSON 直接刷屏、无写文件选项 | `inspect_project`/`read_ladder_il` 输出大 | 上下文膨胀 | PowerShell 重定向到文件再解析 | `--json-out`、`--quiet` | 待修 |
| MCP-011 | 2026-12-16 | 行注释注入位置陷阱：给 `ladnodes_instlist.xmd` 的 POU 行写 type-25 → `ErrLadderToIlTopology`；只改 `ladmodules.xmd`（MAIN + POU 各自模块）则编译正常 | `_work/pou/cmt_debug2.py`/`cmt_debug3.py`：仅改 instlist 失败、仅改 ladmodules 成功；V2.1 实测 Motor1 28 条 + Motor2 26 条 POU 行注释 + MAIN 53 条全部 `OK` | 行注释可进 LAD POU，不需要放弃 POU 内注释 | 注入只在 `plc1/ladmodules.xmd` 逐 `<LadModuleInfo>` 做 `CompressLadNodes`+`CompressLines` 行号顺延 | 原生工具参数支持 POU 行注释；`ladnodes_instlist.xmd` 仅 MAIN 不用动 | 已规避 |
| MCP-012 | 2026-12-16 | `xdp_write_ladder_il` 直接丢弃 `;` 开头行（预处理跳过），`;TITLE:` 注释不进梯形图；且**目标工程已有**的 type-25 行在整份 IL 重写时同样被清（本次 MAIN 重写后 53 条标题需重新注入） | 写含 `;TITLE:` 的 IL 后回读无标题行 | 每次写 MAIN 都要重注入标题注释，且注入后不能再写入 | `inject_rows.py` 映射回读行号后注入；之后只读编译 | 原生 `rowComments` 参数或保留已有行注释的增量写入 | 待修 |
| MCP-013 | 2026-12-16 | LAD Function POU 无 MCP 创建工具，本次用 XML 移植（LAB 建模块→抽 `<LadModuleInfo>`→追加 `ladmodules.xmd` + `poulist.xmd`）；`inspect` 对 LAD POU 无 `sourceCode/code` | `_work/build/build_v2_motor_pou.py` 成功建立 `Motor1`/`Motor2`，编译/调用/回读均 ok | 用户/后续项目无法用一条工具调用创建 LAD POU；POU 内容只能靠编译与 LAB 源 IL 对照 | 脚本封装（LAB IL→XML 移植），已固化 | 提供 `xdp_upsert_lad_pou`/`xdp_read_pou_ladder`；`inspect_project` 返回 LAD 模块 IL/行数 | 已规避（脚本） |
| MCP-016 | 2026-12-16 | `xdp_upsert_global_vars` 输出 `variableCount` 与实际变量数/分布偶有出入；`gfb.xdp` 中 `rStartBtn` 的注释显示为“复位长按定时器”（FB 实例注释字段错位） | 追加 3 个 FB 实例后 `xdp_inspect_project` / `xdp_upsert_global_vars` | 统计/文档小错位，不影响工程 | 以 `stCode` 与工程内 GVT 为准 | 修正字段读取与统计 | 待修 |
| MCP-014 | 2026-12-16 | `xdp_read_ladder_il` 只读 MAIN 模块，无法回读 LAD POU 内部梯形图；`xdp_inspect_project` 对 LAD POU 的 `sourceCode/code` 为空 | V2.0 含 `Motor1`/`Motor2` LAD POU 后 `inspect` 仅返回 `name/pouType/language`，回读 IL 只有 MAIN 652 行，不含两个 POU 的 28/26 行 | 无法用 MCP 校验 POU 内部内容，只能靠编译与 LAB 源 IL 对照 | LAB 源 IL 留档（`_work/pou/Motor1_il.txt`/`Motor2_il.txt`），编译 `pouResults` 校验 | `xdp_read_pou_ladder` 或给 `xdp_read_ladder_il` 加 `module`/`pou` 参数 | 待修 |
| MCP-015 | 2026-12-16 | `xdp_compile_project` 对非 MAIN 模块错误只给 `AllLadNodesCheck`；`xdp_write_ladder_il` 报错行号与回读节点偶有偏移（`NodeNotPlaced`） | 改坏 `Motor1` 的 `DRVI` 操作数 → `ok=false, ladderCheck=AllLadNodesCheck`，无行号/节点提示 | 排查耗时 | 用 LAB 单模块复现逐步定位 | 返回模块名/行/节点/操作数诊断（见 `MCP能力边界与改进路线图.md` §5 P0.3） | 待修 |

### 5.1 2026-12-16 第二轮（自动盖筒 V2.0 电机 POU 重构）补充结论

- **本轮新增 5 条问题**（MCP-011~015）均已在 `MCP能力边界与改进路线图.md` 给出能力边界与 P0~P2 路线；其中 MCP-011 为“非 MAIN 行注释不支持”、MCP-012 为“IL 行注释写入丢”、MCP-013 为“LAD POU 只能 XML 移植”（均已用脚本绕行并写入 `build_v2_motor_pou.py`）。
- **复现脚本**：`_work/pou/pou_comment_probe.py`（行注释破坏）、`_work/pou/ladpou_badrows.py`（LAD 模块真实校验证据）、`_work/pou/lad2_test.py`（2 个 LAD POU + MAIN 调用）、`_work/pou/probe_tbit.py`（ST/全局 FB 连接 T 位）、`_work/pou/motor_probe1~3.py`、`_work/pou/cmotor_test1.py`（C 运动/定时探针）。

### 5.1 新问题记录模板（复制追加）

```markdown
| MCP-0xx | 日期 | 现象/报错原文 | 最小复现（工程/调用 JSON/命令） | 对交付的影响 | 当前绕行方式 | 建议的 MCP 修复 | 待修 |
```

记录原则：
- 保留**原始报错文本**与**最小复现参数**，不要只写“报错了”；
- 同时写“绕行方式”，保证不阻塞当前工程交付；
- 修完 MCP 后在“状态”改为“已修”，并回到本文 §2 更新注意事项；
- 每次工程复盘时把新问题合并进本表，作为下一轮 MCP 迭代输入。

---

## 6. 本次批量调用示例

```powershell
$exe='D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp\src\XinjeXdp.McpServer\bin\Release\net8.0\xinje-xdppro-mcp.exe'
$exe cli batch '@calls.json' --pretty
```

`calls.json`：
```json
[
  {"tool": "xdp_compile_project", "args": {"projectPath": "D:\\AAAprojiect\\自动盖筒\\自动盖筒.xdp"}},
  {"tool": "xdp_read_ladder_il", "args": {"projectPath": "D:\\AAAprojiect\\自动盖筒\\自动盖筒.xdp"}}
]
```
