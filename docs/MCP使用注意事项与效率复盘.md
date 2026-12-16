# MCP 使用注意事项与效率复盘（自动盖筒项目）

> 编写日期：2026-12-15（2026-12-16 第三轮更新：记录页读写、LAD 模块读写、`--json-out`、全模块梯形图校验）
> 适用工程：`自动盖筒.xdp`（信捷 XD5-60T6 + XD-E16YR）
> 工具：`xinje-automation-mcp`（`xdp_*` 19 个工具，XDPPro 3.8.2 无界面引擎）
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


**2026-12-16 第三轮更新（已修）**：`xdp_write_ladder_il` 现在保留 `;` 行并写为 type-25 行注释（`;文本` 单独成行；ASCII 逗号自动转 XDPPro 的 `^*^`；行注释随 `xdp_read_ladder_il` 的 `ilCode` 原样返回）。因此 **IL 读→改→写可以无损往返行注释**（实测 MAIN 652 行含 53 条 `;` 行，写回后 type-25 仍 53 条；两个 POU 模块 102/100 行同样往返成功）。旧流程的 ZIP 注入脚本（`inject_rows.py`）仍保留，但正常情况下不再需要。

**2026-12-16 第三轮新增的硬约束**：type-25 行注释**不能插在 `LD` 行与其 `OR`/`ORI` 并联支路行之间**。`Motor1` 原先在 `LD X6` 行与 `OR HM31` 行之间插了一条注释，导致整个模块 `R5GMTGnLjMS` Ladder→IL 转换失败：`xdp_read_ladder_il(module='Motor1')` 返回 `ladderToIlValid=false`，而 `xdp_compile_project` 当时只查 MAIN，仍报 `OK`（已修：`compile` 现在查全部 LAD 模块并返回 `ladderChecks`）。修正方式：删掉夹在中间的那条注释，把并联支路信息写进上一行的注释。**写 POU 行注释时，注释只能放在整条支路（含所有 OR 分支）之前的独立行。**

**记录页（PLC1-记录）行注释位置**：`修改记录` 是 MAIN 最后一个 GROUP 的标题行；本工程用 `xdp_set_project_record` 写入 `plc1/plcinfo.xmd` 的 `<Comment>`（日常工作记录）与 `<DComment>`（下载信息），并用 `prjinfo.xmd` 的 `ProjectAutherName/ProjectVersion/ProjectDesc/ProjectSerial` 记录工程级版本信息（MCP 保存后自动还原，不再被默认值覆盖）。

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

### 4.1 本次已直接修改（2026-12-15 ~ 2026-12-16 三轮）

**第一轮（2026-12-15，批量调用）**
- **`xinje-xdppro-mcp cli batch`**（`src/XinjeXdp.McpServer/Program.cs`）
  - 一次调用启动一个常驻 `WorkerClient`，顺序执行多个工具；避免每步 8~11 s 引擎启动。
  - 输入：`[{ "tool": "xdp_...", "args": { ... } }, ...]` 或 `{ "calls": [...] }`；支持 `@文件`、`--stop-on-error`、`--pretty`。
  - 输出：`{ ok, total, succeeded, failed, elapsedMs, results:[{ tool, ok, elapsedMs, result }] }`。
  - 实测：`doctor + inspect + compile` 三次调用共 **12.7 s**（其中首调 7.6 s 启动，后续 2.7 s/2.4 s）；拆成三次独立 CLI 约 26 s，且调用越多收益越大。

**第三轮（2026-12-16，记录页 + LAD 模块读写 + 行注释往返）**
- **`xdp_get_project_record` / `xdp_set_project_record`**（`XdpEngine.cs` `HandleGetProjectRecord` / `HandleSetProjectRecord`，`McpToolCatalog.cs` 注册）
  - 读/写 PLC1“记录”页：`comment`=日常工作记录（`plcinfo.xmd <Comment>`）、`dComment`=下载信息（`<DComment>`）；`appendComment`/`appendDComment` 追加；可同时写 `prjinfo.xmd` 的 `projectAuthor/projectVersion/projectDesc/projectSerial/plcProjectMesVersion`。
  - 关键实现：`PLCInfoStruct` 是**值类型**，必须把改后的 boxed 副本 `SetValue` 回 PLC 的 `FJqfEp6hLB` 字段再 `SaveCurrentProject`，否则修改无效。
- **`prjinfo.xmd` 元数据保留**：`OpenProjectInternal` 时从 ZIP 快照 5 个字段；`SaveCurrentProject` 写完后回写（引擎保存会重置为默认 1.0.0/空）。跨 `set_comments`/`write_ladder_il`/`compile` 均保留。
- **`xdp_read_ladder_il` / `xdp_write_ladder_il` 新增 `module` 参数**：默认 MAIN；可传 LAD POU 名（`Motor1`）或索引；`WriteMainLadderInternal` 用 `ResolveLadderModule` 定位 `LadModuleInfo`；`xdp_inspect_project` 新增 `ladModules`。
- **`;` 行保留为 type-25 行注释**：`WriteMainLadderInternal` 预处理不再丢弃 `;` 行，而是加入 `normalizedLines`；`;` 行内中文/符号经引擎写 XML（逗号自动 `^*^`、`<`/`>`/`&` 转义）；读→改→写可无损往返。`write_ladder_il` 返回 `commentRowCount`。
- **`xdp_compile_project` 全模块校验**：`CompileAllOnPlc` 遍历 `ListLadderModules`，每个模块 `ReadMainLadderInternal(sel)` 检查 `ladderToIlValid`；新增 `ladderChecks:[{module,index,result,ok}]`；`ladderCheck` 失败时带模块名（如 `ErrLadderToIlTopology (Motor1)`）。
- **CLI `--json-out <file>` / `--quiet`**：`cli <tool>` 与 `cli batch` 均支持；`--json-out` 写 UTF-8 无 BOM JSON；`--quiet` 不输出 stdout。
- 构建：`dotnet build XinjeAutomationMcp.sln -c Release --no-restore` 通过（0 警告 0 错误）。

### 4.2 待后续修改（按优先级）

**P0（直接影响工程可用性）**
1. **原生行注释/标题写入**：`xdp_write_ladder_il` 现已支持 IL 内 `;` 行无损写入；**仍缺** `rowComments` 结构化参数与 `preserveRowComments` 合并选项（整份重写仍清该模块旧行注释，需把读出的 `;` 行带上）。`xdp_build_project` 的 `mainLadderIl` 同样可带 `;` 行（走同一实现）。
2. **暴露“保留模块组态”的写入能力**：写 POU/IL/GV 时不丢 `ModuleData`，或提供 `xdp_set_module_config`（至少支持 XD-E16YR/E16Y 槽位）。
3. **`xdp_upsert_lad_pou`**：一键建立 LAD Function POU（现仍需 LAB+XML 移植；创建后可用 `write_ladder_il(module=...)` 编辑）。
4. **统一写入顺序/事务**：`xdp_apply_changes` 一次完成 POU/GV/IL/comments/行注释，减少“写 A 清 B”的隐性顺序问题。
5. **更清晰的 IL 校验诊断**：`EleOpSignErr`/`ParamErr` 给出行号/操作数与建议；减少 `NodeNotPlaced` 映射偏差。

**P1（ST/POU 能力）**
6. **ST 中提供定时/边沿标准写法**：函数内 `TON`/`TMR_FB` 声明或内置 `Timer(...)` 助手。
7. **ST 运动辅助**：提供受支持的 `DRVI/DRVA/ZRN/STOP` 安全封装，或文档化“运动仅留 LAD”并提供 LAD 模板。
8. **POU 间调用/编译顺序**：输出依赖图与失败 POU 完整源码定位。
9. **全局变量表注释字段映射**（`xdp_upsert_global_vars` 的 `variableCount`、`stCode` 注释错位，MCP-016）。

**P2（体验与健壮性）**
10. **`xdp_diff_project` / `xdp_validate_project`**：变更摘要、与快照差异、未保存风险。
11. **批量多工程/多任务**：`cli batch` 按 `projectPath` 分组复用已打开工程。
12. **参考工程兼容诊断**：`AllLadNodesCheck` 给具体节点（现 `ladderChecks` 已能定位到模块，节点级仍缺）。
13. **包内版本化/自检**：`xdp_doctor` 记录 STToC/ARM GCC 版本；反射字段缺失时给出版本不兼容提示。
14. **文档与技能沉淀**：能力表、坑表、错误码→修复表同步到 MCP 仓库 README/SKILL（本轮已同步）。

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
| MCP-010 | 2026-12-15 | `cli` 输出大 JSON 直接刷屏、无写文件选项 | `inspect_project`/`read_ladder_il` 输出大 | 上下文膨胀 | PowerShell 重定向到文件再解析 | `--json-out`、`--quiet`（**已实现 2026-12-16**） | **已修（第三轮）** |
| MCP-011 | 2026-12-16 | 行注释注入位置陷阱：给 `ladnodes_instlist.xmd` 的 POU 行写 type-25 → `ErrLadderToIlTopology`；只改 `ladmodules.xmd`（MAIN + POU 各自模块）则编译正常 | `_work/pou/cmt_debug2.py`/`cmt_debug3.py`：仅改 instlist 失败、仅改 ladmodules 成功；V2.1 实测 Motor1 28 条 + Motor2 26 条 POU 行注释 + MAIN 53 条全部 `OK` | 行注释可进 LAD POU，不需要放弃 POU 内注释 | 注入只在 `plc1/ladmodules.xmd` 逐 `<LadModuleInfo>` 做 `CompressLadNodes`+`CompressLines` 行号顺延 | 原生工具参数支持 POU 行注释；`ladnodes_instlist.xmd` 仅 MAIN 不用动 | 已规避（第三轮后可用 `;` 行直接写，不必 ZIP 注入） |
| MCP-012 | 2026-12-16 | `xdp_write_ladder_il` 直接丢弃 `;` 开头行（预处理跳过），`;TITLE:` 注释不进梯形图；且**目标工程已有**的 type-25 行在整份 IL 重写时同样被清（本次 MAIN 重写后 53 条标题需重新注入） | 写含 `;TITLE:` 的 IL 后回读无标题行 | 每次写 MAIN 都要重注入标题注释，且注入后不能再写入 | `inject_rows.py` 映射回读行号后注入；之后只读编译 | 原生 `rowComments` 参数或保留已有行注释的增量写入 | **已修（第三轮：`;` 行可写入 type-25，读→写无损往返）** |
| MCP-013 | 2026-12-16 | LAD Function POU 无 MCP 创建工具，本次用 XML 移植（LAB 建模块→抽 `<LadModuleInfo>`→追加 `ladmodules.xmd` + `poulist.xmd`）；`inspect` 对 LAD POU 无 `sourceCode/code` | `_work/build/build_v2_motor_pou.py` 成功建立 `Motor1`/`Motor2`，编译/调用/回读均 ok | 用户/后续项目无法用一条工具调用创建 LAD POU；POU 内容只能靠编译与 LAB 源 IL 对照 | 脚本封装（LAB IL→XML 移植），已固化 | 提供 `xdp_upsert_lad_pou`/`xdp_read_pou_ladder`；`inspect_project` 返回 LAD 模块 IL/行数 | 部分修（第三轮：`module` 读写已有 LAD 模块；新建仍需 LAB+XML 移植） |
| MCP-016 | 2026-12-16 | `xdp_upsert_global_vars` 输出 `variableCount` 与实际变量数/分布偶有出入；`gfb.xdp` 中 `rStartBtn` 的注释显示为“复位长按定时器”（FB 实例注释字段错位） | 追加 3 个 FB 实例后 `xdp_inspect_project` / `xdp_upsert_global_vars` | 统计/文档小错位，不影响工程 | 以 `stCode` 与工程内 GVT 为准 | 修正字段读取与统计 | 待修 |
| MCP-014 | 2026-12-16 | `xdp_read_ladder_il` 只读 MAIN 模块，无法回读 LAD POU 内部梯形图；`xdp_inspect_project` 对 LAD POU 的 `sourceCode/code` 为空 | V2.0 含 `Motor1`/`Motor2` LAD POU 后 `inspect` 仅返回 `name/pouType/language`，回读 IL 只有 MAIN 652 行，不含两个 POU 的 28/26 行 | 无法用 MCP 校验 POU 内部内容，只能靠编译与 LAB 源 IL 对照 | LAB 源 IL 留档（`_work/pou/Motor1_il.txt`/`Motor2_il.txt`），编译 `pouResults` 校验 | 给 `xdp_read_ladder_il` 加 `module` 参数并补 `inspect.ladModules` | **已修（2026-12-16 第三轮）** |
| MCP-015 | 2026-12-16 | `xdp_compile_project` 对非 MAIN 模块错误只给 `AllLadNodesCheck`；`xdp_write_ladder_il` 报错行号与回读节点偶有偏移（`NodeNotPlaced`） | 改坏 `Motor1` 的 `DRVI` 操作数 → `ok=false, ladderCheck=AllLadNodesCheck`，无行号/节点提示 | 排查耗时 | 用 LAB 单模块复现逐步定位 | 返回模块名/行/节点/操作数诊断（见 `MCP能力边界与改进路线图.md` §5 P0.3） | 部分修（第三轮：模块级 `ladderChecks`；节点/行号粒度仍缺） |
| MCP-017 | 2026-12-16 | 无记录页/工程信息读写工具；`prjinfo.xmd` 的 `ProjectAutherName/ProjectVersion/ProjectDesc/ProjectSerial` 在 MCP 保存后被重置默认；无法按 SOP 5.4 写创建日期/创建人/版本/修改记录 | 读取 `自动盖筒.xdp`：`Comment` 为默认空模板、`ProjectVersion=1.0.0`、作者空；手工补 `prjinfo.xmd` 后一保存即被覆盖 | SOP `[P246]-[P252]` 修改记录无法落地到“PLC1-记录”页 | 手工改 `plcinfo.xmd`（易被覆盖）/写 `Comment` 占位 | 新增 `xdp_get_project_record`/`xdp_set_project_record` + `inspect` 返回 `record/projectInfo` + 保存后保留 `prjinfo.xmd` 元数据 | **已修（2026-12-16 第三轮）** |
| MCP-018 | 2026-12-16 | LAD POU 行注释插在 `LD` 行与 `OR` 并联支路行之间 → 模块 Ladder→IL 转换失败（`ladderToIlValid=false`），但 `xdp_compile_project` 只查 MAIN 仍报 `OK`，问题被掩盖到 `read_ladder_il(module=...)` 才暴露 | `Motor1` 在 `LD X6`/`OR HM31` 之间插注释 → 读回 `ladderToIlValid=false, nodes=76`；编译仍 `OK` | POU 内部逻辑不可校验；注释位置成隐形雷区 | 删掉夹在支路中间的注释并合并到上一行（`fix_motor1_comments.py`）；POU 注释只写在整条支路前的独立行 | `xdp_compile_project` 增加全模块 `ladderChecks`（已修）；`xdp_read_ladder_il(module=...)` 已可用（已修） | **已修（2026-12-16 第三轮）** |
| MCP-019 | 2026-12-16 | `xdp_write_ladder_il` 整份重写仍会清空**该模块原有** type-25 行注释（含 POU 模块）；`xdp_read_ladder_il` 的 `ilCode` 已含 `;` 行，但只有第三轮才接受写回 | 写 MAIN IL（无 `;` 行）后 MAIN type-25 由 107→54、instlist 53→0；重写 Motor1 后 Motor1 注释 28→0 | 每次写都要把所有 `;` 行带上，否则丢注释 | 读出的 `ilCode` 原样写回（含 `;` 行）；或保留 ZIP 注入脚本兜底 | 提供 `preserveRowComments=true`/增量写入（未做）；文档已注明 | 待修（已可无损往返） |
| MCP-020 | 2026-12-16 | `xdp_inspect_project` 的 `ladModules.commentRowCount` 初版把网格列分隔符 `;` 误当注释行（结果=行数）；后改为“行数−节点行数”，网格行数含末尾空行导致 +1 | `ladModules` 初版 `commentRowCount`=302/57/53；二版 54/27/27；终版 53/26/26 | 仅统计展示，不影响工程 | 以 XML 的 `,25,;` 计数为准 | 终版已按节点行数修正为 53/26/26 | **已修（2026-12-16 第三轮）** |
| MCP-021 | 2026-12-16 | 每次调用都重新解包+`Open()` 工程（~2.2~2.5 s），连续读/编译/回读重复付费；没有搜索/补丁类工具，小改也必须整份读 53 KB IL 再整份写 | 5 次调用 batch 中后 4 次各 ~2.2 s；改一个定时器需读 53 KB + 写整份 | 反复修改时单次操作被 10 s 启动 + 2.2 s 重开淹没 | 原先合并成一个 batch 减少启动次数 | 会话内工程缓存 + `xdp_patch_ladder_il` + `xdp_search_project` + `xdp_read_ladder_il(includeNodes:false)` | **已修（2026-12-16 第四轮）** |
| MCP-022 | 2026-12-16 | `xdp_inspect_project` 全量输出 238 KB（`registerComments` 181 KB + `mainLadder.nodes` 45 KB），`read_ladder_il` 含节点 53 KB | `inspect` 一次 292 943 B stdout；`read_ladder_il` 52 883 B | 上下文膨胀、易截断后重查、token 成本高 | 用 `--json-out` 落盘后脚本筛 | `inspect` 默认精简 12.7 KB + 开关；`read_ladder_il` 加 `includeNodes`（7.7 KB）；`search_project` 直接回答定位问题 | **已修（2026-12-16 第四轮）** |
| MCP-023 | 2026-12-16 | 无原生 LAD POU 创建工具（原 MCP-013 遗留）：新建 LAD POU 需 LAB 工程 + ZIP XML 移植 | 新建 `FeederPOU` 用旧法需建 LAB、编译、抽 XML、追加两处 XML、再写 IL | 无法一条命令建 POU | LAB+XML 移植脚本 | `xdp_upsert_lad_pou`（ZIP 追加空模块+POUInfo → 引擎重开 → IL 布局 → 保存 → 回读）；`overwrite`/`comment` 支持 | **已修（2026-12-16 第四轮）** |
| MCP-024 | 2026-12-16 | 旧文档称“MCP 写操作清 `ModuleData`”；第四轮复测 `configmodule/*` 与 `plcdata.xmd` 模块段全部逐字节保留 | 参考工程 `write_ladder_il`/`upsert_st_pou`/`upsert_global_vars`/`set_comments`/`delete_pou` 前后 MD5 对比 | 之前误判会丢组态、要求 GUI 重配 | 无（实际保留） | 更正文档；仍无模块组态写入工具 | **文档已更正（第四轮）** |
| MCP-025 | 2026-12-16 | 旧工程（XDPPro 3.8.0b 生成）在 3.8.2 下 `xdp_compile_project` 报 `AllLadNodesCheck`，但 `ladderChecks` 全 OK、8 个 POU 全通过 | 对 `自动运领0804最新版.xdp` 编译 | 容易误认为 MCP 弄坏/被误导去整份重写 | `patch_ladder_il` 小改 + 编译对比 | 文档说明；后续可增加“旧工程兼容基线”检测 | 待观察 |

### 5.1 2026-12-16 第二轮（自动盖筒 V2.0 电机 POU 重构）补充结论

- **本轮新增 5 条问题**（MCP-011~015）均已在 `MCP能力边界与改进路线图.md` 给出能力边界与 P0~P2 路线；其中 MCP-011 为“非 MAIN 行注释不支持”、MCP-012 为“IL 行注释写入丢”、MCP-013 为“LAD POU 只能 XML 移植”（均已用脚本绕行并写入 `build_v2_motor_pou.py`）。
- **复现脚本**：`_work/pou/pou_comment_probe.py`（行注释破坏）、`_work/pou/ladpou_badrows.py`（LAD 模块真实校验证据）、`_work/pou/lad2_test.py`（2 个 LAD POU + MAIN 调用）、`_work/pou/probe_tbit.py`（ST/全局 FB 连接 T 位）、`_work/pou/motor_probe1~3.py`、`_work/pou/cmotor_test1.py`（C 运动/定时探针）。

### 5.2 2026-12-16 第三轮（记录页 + LAD 模块读写 + 行注释往返）补充结论

第三轮把 MCP 从“能生成”推进到“能读写记录页 + 能读写 LAD POU + 行注释可往返”，对应登记表 MCP-010/012/014/015/017/018/019 已修或部分修：

- **新增工具**：`xdp_get_project_record` / `xdp_set_project_record`（读/写 PLC1“记录”页 `Comment`、`DComment`，以及 `prjinfo.xmd` 的 `ProjectAutherName/ProjectVersion/ProjectDesc/ProjectSerial/PLCProjectMesVersion`；支持 `appendComment/appendDComment` 追加）。`xdp_inspect_project` 现在返回 `record` 与 `projectInfo`。
- **prjinfo.xmd 保留机制**：XDPPro 引擎保存时会把 `prjinfo.xmd` 重置为默认值（`ProjectVersion=1.0.0`、作者/描述/序列号空）。MCP 在 `OpenProjectInternal` 时快照这些字段、在 `SaveCurrentProject` 后写回，从而跨 `set_comments`/`write_ladder_il`/`compile` 等后续保存持久保留（实测 `ProjectAutherName=ZengGan`、`ProjectVersion=2.1.0` 在多次保存后仍在）。注意：`prjinfo.xmd` 的 `XDPProVer` 会被引擎改成当前版本，属正常。
- **`xdp_read_ladder_il` / `xdp_write_ladder_il` 新增 `module` 参数**：默认 MAIN；可传 LAD POU 名（如 `Motor1`）或模块索引。`xdp_inspect_project` 新增 `ladModules`（`index/caption/rowCount/commentRowCount/isMain`）。实测两 POU 往返写入 `ladderToIlValid=true`、编译 `OK`。
- **行注释写入**：`;` 行保留并落为 type-25（含逗号转义 `^*^`、XML 转义 `&lt;`/`&gt;`/`&amp;`）；读出→写回无损。
- **编译校验覆盖全模块**：`xdp_compile_project` 新增 `ladderChecks: [{module,index,result,ok}]`，`ladderCheck` 取首个失败模块（如 `ErrLadderToIlTopology (Motor1)`）。负向测试：在 `Motor1` 的 `LD X6` 与 `OR HM31` 之间插注释 → `ok=false, ladderCheck="ErrLadderToIlTopology (Motor1)"`。
- **CLI**：`--json-out <file>` 与 `--quiet` 支持 `cli <tool>` 与 `cli batch`；`--json-out` 写 UTF-8 无 BOM 的 JSON，`--quiet` 不打印 stdout。
- **仍待修**：`xdp_upsert_lad_pou`（一键创建 LAD POU）未做，LAD POU 仍需 LAB+XML 移植或“先有模块再 `write_ladder_il(module=...)`”；`xdp_write_ladder_il` 仍是整份替换（不清除同工程其它模块的 POU/注释，但**会清空该模块原有的行注释**，需把 `;` 行写进 IL）；`ModuleData`/扩展模块组态仍无工具；错误诊断仍以模块级为主。
- **本工程最终状态**：`自动盖筒.xdp` V2.1.0，MD5 `bfcaa4fcdf8dd62fa649711dfaf5148a`，size 27205；3 模块（MAIN 301 行/53 注释；Motor1 54 行/26 注释；Motor2 52 行/26 注释；instlist 53 注释）；编译 `ok=true, ladderCheck=OK, ladderChecks 3×OK, pouResults Motor1/Motor2 LAD true`；记录页含 V1.0.0（2026年12月15日，ZengGan）+ V2.1.0（2026年12月16日，ZengGan）两条修改记录。
- **复现/验证脚本**：`_work/pou/final_verify.py`、`_work/pou/test_record_tools.py`、`_work/pou/test_pou_ladder.py`、`_work/pou/test_negative_laddercheck.py`、`_work/pou/test_cli_flags.py`、`_work/pou/fix_motor1_comments.py`、`_work/pou/update_record_text2.py`。

### 5.3 2026-12-16 第四轮（效率复盘 + 快速改程序工具）补充结论

- **新增 3 个工具**：`xdp_search_project`（全工程搜索，0.1 s 级）、`xdp_patch_ladder_il`（定向 find/replace + dryRun + 自动保存回读）、`xdp_upsert_lad_pou`（一键新建/更新 LAD POU）。
- **会话内工程缓存**：同一 worker 内同一 `.xdp`（文件未被外部修改）只打开一次；后续调用 `projectCacheHit:true`，读 10~20 ms、编译 0.12~0.2 s、带保存改写 0.3~0.5 s。缓存按“路径+长度+mtime”校验，外部修改自动失效；`build_project` 复开、`upsert_lad_pou`/`set_project_record` 回读使用强制重载，确保是真回读。
- **输出精简**：`xdp_inspect_project` 默认 12.7 KB（原 238 KB）：不再默认返回 6543 条 `registerComments` 与 602 个 `mainLadder.nodes`（改返回 40 条样本 + 计数 + `registerCommentsOmitted`）；按需用 `includeRegisterComments`/`includeLadderNodes`/`includeLadder`。`xdp_read_ladder_il` 加 `includeNodes`（MAIN 53 KB→7.7 KB）。
- **计时字段**：`workerMs`（每次）、`openMs`（首次打开）、`saveMs`（写入保存）、`projectCacheHit`。**诊断慢先看这 4 个数**。
- **预检**：`xdp_write_ladder_il` 对“`;` 行紧跟 `OR`/`ORI` 行”直接拒绝并给建议（MCP-018 的硬约束变成工具级保护）；整份重写丢行注释时返回 `rowCommentsDropped`/`rowCommentWarning`（MCP-019）。
- **更正**：第三轮文档曾写“MCP 写入会清 `ModuleData`”；第四轮复测（参考工程 `自动运领0804最新版.xdp`）：`plc1/configmodule/{io,axisconfig,axisgroupconfig,modbustcp,pidconfig}.xmd` 与 `plc1/plcdata.xmd` 的 `BDModuleData/EDModuleData/PoExModuleData/ConfigDatas/GBOX_4G/PLCSerial3` 在 `write_ladder_il`/`upsert_st_pou`/`upsert_global_vars`/`set_comments`/`delete_pou` 后**逐字节保留**。仍然没有“写模块组态”的工具（XD-E16YR 需 GUI 配一次），但已有组态不会被 MCP 写操作清掉。
- **参考工程旧版问题**：`自动运领0804最新版.xdp`（XDPPro 3.8.0b 生成）在 3.8.2 下 `xdp_compile_project` 报 `ladderCheck="AllLadNodesCheck"`；`ladderChecks` 9 个模块全 OK、8 个 LAD POU 全部 `compileSuccess=true`，`gvtRuleErrors=[]`。属旧工程兼容性/语义差异，**不要**用 MCP 整份重写去“修”；改程序用 `patch_ladder_il` 小改先验证。
- **新技能**：`skills/xinje-xdp-fast-edit/SKILL.md`（通用“用 MCP 快速改 XDPPro 程序”手册，不绑定公司 SOP）。
- **新报告**：`docs/MCP效率复盘与第四轮优化.md`（耗时拆解、实测数据、工具决策表入口）。
- **复现/验证脚本**：`_work/perf/measure.py`（启动税/输出体积）、`measure_workflow.py`、`test_cache.py`、`test_round4.py`、`test_round4b.py`、`test_stale_state.py`、`probe_preserve_all.py`、`probe_preserve_st.py`。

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