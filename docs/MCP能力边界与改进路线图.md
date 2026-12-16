# 信捷 MCP（xinje-xdppro）能力边界与改进路线图

> 编写日期：2026-12-16（第三轮更新：记录页读写、LAD 模块读写、行注释往返、全模块梯形图校验、`--json-out`）
> 依据：本机 `XinjeXdp.Worker` / `xinje-xdppro-mcp` 源码阅读 + 自动盖筒工程三轮实测（`自动盖筒.xdp` V1.0→V2.1.0）。
> 配套文档：`MCP使用注意事项与效率复盘.md`（踩坑记录、问题登记表 MCP-001~020）、`xinje_toolchain_notes.md`（A/B/C 级指令实测）。
> 环境：XDPPro 3.8.2_20261106，.NET 8 SDK，XDP 工具链 `arm-none-eabi-gcc`，PLC 机型 XD5-60T6 + XD-E16YR。

---

## 1. 结论速览

| 维度 | 能到什么程度 |
|---|---|
| 工程文件（`.xdp`） | ✅ 可无界面创建/打开/保存/读取；可指定机型（555 款目录）；**不能**组态扩展模块/IO/轴参数（`ModuleData` 无工具，只能 GUI 配置） |
| 变量与类型 | ✅ 用户 `STRUCT`、`VAR_GLOBAL`（含 RETAIN/`AT &HDxx` 映射）、全局 FB 实例（`TMR_FB`/`R_TRIG`/`F_TRIG`） |
| 编程语言 | ✅ C Function/FunctionBlock POU；✅ ST Function/FunctionBlock POU（ST→C→ARM GCC）；⚠️ LAD Function POU **无创建工具**（本次实测可用 XML 移植实现；建好后可用 `xdp_write_ladder_il` 的 `module` 参数读写）；✅ MAIN 图形梯形图（IL 写入，支持 GROUP/STL/多分支/定时器/运动指令） |
| 编译校验 | ✅ 全量规则检查 + 全部 POU 原生编译 + **全部 LAD 模块**拓扑检查（`ladderChecks`，MAIN + LAD POU 逐模块）+ 往返复开校验；❌ 不能烧录/下载/在线监控/仿真/导出固件 |
| 指令支持 | 梯形图 IL 可写 `LD/LDI/LDP/LDF/AND/ANI/OR/ORI/ORB/ANB/MPS/MRD/MPP/TMR/MOV/DMOV/ZRST/INC/DINC/SUB/DRVI/DRVA/ZRN/STOP/SET/RST/` 及 POU 调用；`CALL` 不支持；ST 不支持运动/定时器/位逻辑指令；C 可调底层 `__A_*` 但属未公开接口 |
| 注释 | ✅ 软元件注释批量写入；✅ **MAIN 与 LAD POU 模块行注释（type-25）可用 IL 内 `;` 行无损读写**（`read_ladder_il` 的 `ilCode` 含 `;` 行，写回即保留；ASCII 逗号自动转 `^*^`）；仍可 ZIP 注入。⚠️ 行注释不可插在 `LD` 行与其 `OR`/`ORI` 并联支路行之间（整模块 LadderToIL 失败） |
| 记录/版本 | ✅ **新增 `xdp_get_project_record`/`xdp_set_project_record`**：读写 PLC1“记录”页（日常工作记录 `Comment`、下载信息 `DComment`）与 `prjinfo.xmd` 工程信息（作者/版本/描述/序列号）；`prjinfo.xmd` 字段跨 MCP 保存保留 |
| 性能 | ❌ `cli <tool>` 每次冷启动 8~11s；✅ `cli batch`（实测 3 次调用共 12.7s，后续调用 2~3s/次）；✅ `--json-out`/`--quiet`；`serve` 常驻 |

一句话：**“生成可编译、可打开、可校验的工程 + 读写记录页/版本信息 + 读写 LAD POU 梯形图与行注释”这一层已打通；“修改组态/在线调试/LAD POU 一键创建/错误诊断/性能”仍是短板。**

---

## 2. 工具清单与调用形态

### 2.1 架构

```text
AI Agent / CLI
  └─ xinje-xdppro-mcp.exe (net8.0)
       ├─ cli <tool> @args.json        单次调用（每次新 worker，冷启动 8~11s）
       ├─ cli batch @calls.json        本次新增：一个 worker 连续跑多个 tool
       └─ serve (stdio JSON-RPC 2.0)   常驻 MCP，适合工具宿主
            └─ XinjeXdp.Worker.exe (net48, 隔离 AppDomain) → XDPPro 引擎 DLL
                 ├─ STToC / IEC_POU_Translater（ST→C / IEC 语义）
                 ├─ CCompiler + arm-none-eabi-gcc（交叉编译）
                 └─ 梯形图模块 / 注释 / GVT / POU 管理器
```

- worker 进程生命周期与父进程绑定；`--parent-pid` 退出自动清理 `tmp/<pid>` 临时目录。
- 单次请求超时 120s（`WorkerClient.CallAsync` 硬编码）；`serve` 模式按行读 JSON-RPC，支持 `Content-Length` 与换行两种 framing。
- 引擎加载靠反射访问混淆后的内部类型/字段（`.NET Reactor` 名称如 `wxEV1KQIRl`、`JJjVUVmfS9`），**对 XDPPro 版本敏感**。

### 2.2 19 个 PLC 工具

| 工具 | 能力 | 实测边界 |
|---|---|---|
| `xdp_doctor` | 安装目录/版本/指令数(607)/机型目录(555)/工具链存在性/零 GUI 校验 | 只读；约 7.8s |
| `xdp_list_models` | 555 款机型检索与后缀归一化（`XDH-60T4-E`→`XDH-60T4`） | 可带 `includeRegisters` 查寄存器范围；约 7.9s |
| `xdp_create_project` | 按机型新建 `.xdp` | 仅空工程，无 IO 组态 |
| `xdp_inspect_project` | 机型/架构/结构体/GVT/POU/MAIN 梯形图 IL/`ladModules`/`record`/`projectInfo`/软元件注释样本；默认精简 ~13 KB | 全量软元件注释（`includeRegisterComments`）与节点坐标（`includeLadderNodes`）按需打开；LAD POU 的 `sourceCode/code` 为空，用 `ladModules`+`read_ladder_il(module=...)`；`stCode` 中 FB 实例注释错位（MCP-006） |
| `xdp_upsert_structs` | 用户 IEC `STRUCT`（成员名/类型/注释） | 16 位对齐由用户保证 |
| `xdp_upsert_global_vars` | 全局变量（`keep`→RETAIN、`mapAddress`→`AT &HDxx`、FB 实例类型直接写 `TMR_FB`/`R_TRIG`/`F_TRIG`） | FB 实例自动分配匿名 `D35004+`；`replaceAll=false` 合并但保留顺序/注释可能有出入；写操作会清 `ModuleData` |
| `xdp_upsert_c_pou` | C Function/FunctionBlock POU + 原生 ARM GCC 编译，返回 `compilerOutput` | 宏 `#define SysRegAddr_*` 按用到的区域组合；`__A_DRVI` 等可链接但参数为 `INT*` 且无状态输出（非公开 API）；函数体可用 `static` 变量；支持全局 FB 实例 `TMR_FB_BODY(&x)` |
| `xdp_upsert_st_pou` | IEC ST Function/FunctionBlock → STToC 生成 C → ARM GCC；失败返回行列级诊断 | ST 不能写 `TMR`、`LD/OUT/SET/RST/INC/DINC`、`DRVI/DRVA/ZRN/STOP`；需用 GV 声明 `TMR_FB/R_TRIG/F_TRIG` 实例以命名参数调用；`Sxx := TRUE`、`M0 := TRUE`、`Y20 := ...`、`Y10000`、`HD/HSD/DINT#HD` 可用；`T0 := 15` 类型不匹配 |
| `xdp_delete_pou` | 按名删除 POU | — |
| `xdp_read_ladder_il` | 读任意 LAD 模块为 IL + 节点坐标（`module` 可选：MAIN 默认 / POU 名 / 索引） | ✅ 可读 LAD POU（`Motor1` 76 节点/102 行）；`ilCode` 含 `;` 行注释；`ladderToIlValid` 反映该模块原生 Ladder→IL 是否通过 |
| `xdp_write_ladder_il` | 将 IL 原生布局写入指定 LAD 模块（`module` 可选） | 整份替换该模块；**`;` 行保留为 type-25 行注释**（逗号→`^*^`）；读→写可无损往返；仍会清空该模块旧行注释（除非带上 `;` 行）；保留其它模块与软元件注释；`TMR` 两操作数自动补 `K100`；裸 POU 名自动补 `()`；**注释不可夹在 `LD` 与 `OR` 并联支路行之间** |
| `xdp_set_comments` | 批量软元件注释（键名大写归一化） | 写操作不破坏 POU；保留其它地址已有注释（本次 212 条生效、库内 6543 条含历史） |
| `xdp_compile_project` | 规则检查 + 全部用户 POU 编译 + **全模块梯形图检查**（`ladderChecks`）+ 往返复开校验 | 返回 `ok/ladderCheck/ladderChecks/gvtRuleErrors/pouResults`；LAD POU 的 `pouResults` 逐项返回；模块级定位（如 `ErrLadderToIlTopology (Motor1)`）；节点级诊断仍粗 |
| `xdp_get_project_record` | 读 PLC1“记录”页与工程信息 | 返回 `record:{comment,dComment,createDate,xdpProVersion}` + `projectInfo:{projectAutherName,projectVersion,projectDesc,projectSerial,plcProjectMesVersion}` |
| `xdp_set_project_record` | 写 PLC1“记录”页与工程信息并保存 | `comment`/`dComment` 全量或 `appendComment`/`appendDComment` 追加；`projectAuthor/projectVersion/projectDesc/projectSerial/plcProjectMesVersion` 写 `prjinfo.xmd` 并在后续保存中保留 |
| `xdp_search_project` | 全工程搜索（梯形图指令/行注释、ST/C POU 源码、软元件注释、记录页） | 返回 `module`+IL 行号；`pattern` 子串或 `regex`；`scope=all|ladder|pou|comments|record`；0.1 s 级（缓存后） |
| `xdp_patch_ladder_il` | 单模块 find/replace 补丁（可 dryRun） | 读全量 IL→替换→写回→保存→回读；不丢其它行注释；`count` 限次数；被 `LD/OR` 注释预检保护；实测 0.37~0.52 s（缓存后） |
| `xdp_upsert_lad_pou` | 新建/更新 LAD Function/FunctionBlock POU 并可选写 IL | 自动追加空模块+POUInfo（ID 顺延）；`overwrite`/`comment`；返回回读与 `ladderToIlValid` |
| `xdp_write_ladder_il`（增强） | 同前 | `;` 行可写 type-25；紧跟 `OR/ORI` 的 `;` 行预检拒绝；丢注释时返回 `rowCommentsDropped`/`rowCommentWarning`；结果含 `workerMs/openMs/saveMs/projectCacheHit` |
| `xdp_build_project` | 声明式一次完成 创建→结构体→C/ST POU→GV→MAIN IL→注释→保存→复开校验 | 顺序固定（C/ST 先预注册、GV 后置、再编译、写 MAIN），`mainLadderIl` 可含 `;` 行注释；**仍不接受 LAD POU** |

---

## 3. 分项能力边界详解

### 3.1 机型/工程/组态

- 能做到：机型归一化建工程；读取/保存全部 XML 包内文件（`plc1/ladmodules.xmd`、`plc1/ladnodes_instlist.xmd`、`plc1/poulist.xmd`、`plc1/plcdata.xmd`、`plc1/regcomment.xmd`、`plc1/configmodule/*.xmd` 等本就是 ZIP 内 XML，工具解压→加载→回写）。
- 不能做到：
  - 扩展模块组态（`plc1/configmodule/*`、`plc1/plcdata.xmd` 的模块段）：没有“写组态”的工具，需在 XDPPro GUI 配一次。**第四轮复测：已有的组态（`io.xmd`、`axisconfig.xmd`、`modbustcp.xmd`、`BD/EDModuleData`、`ConfigDatas` 等）在 MCP 写入后逐字节保留**（旧版文档“写操作清 ModuleData”的说法已更正）。
  - 脉冲参数/轴参数（SFD/VH/VC 等工程参数）、寄存器范围/掉电保持范围设置、密码/加密、工程模板/机型切换。
  - 通信配置（Modbus/以太网/EIP，`configmodule/*`）、HMI 变量导出。

### 3.2 MAIN 图形梯形图 IL 能力

已实测可用（详见 `_work/build/main_il_clean.txt` 741 行、`main_il_v2_clean.txt` 599 行全量编译通过）：

| 类别 | 指令/写法 | 备注 |
|---|---|---|
| 触点/线圈 | `LD/LDI/LDP/LDF/AND/ANI/ANDP/ANDF/OR/ORI/ORP/ORF/OUT` | 比较触点 `LD= HD100 K0`、`LD<> HD32 HD33`、`LD> HD2010 K3600` 可用 |
| 块 | `ORB`、`ANB`（部分场景 `ErrLadderToIlTopology`）、`MPS/MRD/MPP`（条件性） | 复杂混合边沿/OR 需拆梯级；`ORB` 在 `LD HM1 AND HM10 ANI M8` + `LD M300 AND M8 ORB` 这种两分支可用 |
| 定时器 | `TMR T5 K30 K100`、`TMR T6 HD100 K100` | 前一行必须有条件（`LD SM0` 或逻辑条件），否则拓扑失败；2 操作数自动补 K100 |
| 数据 | `MOV/DMOV/SUB/INC/DINC/ZRST` | `MOV K1 HM3` 报 `EleOpSignErr`（位地址请用 `SET/RST`）；`ZRST` 可跨位/字区（`ZRST HD2030 HD2034`、`ZRST Y10000 Y10017`、`ZRST S10 S199`） |
| 运动 | `DRVI K±99999999 HD1020 HD1022 Y0 Y2`、`DRVA`、`ZRN K1 Y0`、`STOP Y0 K0/K1` | 操作数元数据：脉冲数/速度（D/HD 32 位）、加减速（16 位）、脉冲输出 Y、方向 Y；`STOP` 操作数 Y、K0/K1 |
| 流程 | `GROUP/GROUPE`、`STL S10 ... STLE`、`SET/RST`（M/S/Y/HM）、`S10` 可直接 `SET` | `STL` 步内可调用 ST/LAD POU（`LD SM0 / S10Act()` 实测） |
| POU 调用 | 裸名 `Motor1` 自动归一 `Motor1()`；或直接 `Motor1()` | `CALL` 报 `NotSupportOpType` |
| 注释 | `;` 开头行（type-25 行注释）/`//`/`(* *)` | ✅ `;` 行经 `xdp_write_ladder_il` 直接落 type-25（无损往返）；`//`、`(* *)` 仍被跳过。仍可 ZIP 注入（只改 `ladmodules.xmd`，不要给 `ladnodes_instlist.xmd` 写 POU 行）。**`;` 行不能夹在 `LD` 行与 `OR`/`ORI` 并联支路行之间** |

不能/受限：
- 同一 rung 内 `MCS/MCR` 只有带并行分支时保留（会被压缩折叠）；带操作数直接 `OpNumErr`。
- 不支持 `CALL`；MAIN 调用 POU 语法为 0 参 `Name()`（LAD POU 移植路径无参数；C/ST POU 的 `parameters` 声明见各自工具说明，MAIN 侧带参调用语法未实测）。
- ~~行注释无法随 `xdp_write_ladder_il` 写入~~ → 已支持（`;` 行）；整份重写仍会清该模块旧注释，需带上 `;` 行或后续加 `preserveRowComments`。

### 3.3 LAD Function POU（本次重点实测）

- MCP 现状（第三轮后）：仍**没有** `xdp_upsert_lad_pou`（建 LAD 模块仍需 LAB+XML 移植）；但 `xdp_read_ladder_il`/`xdp_write_ladder_il` 已支持 `module` 参数读写 LAD POU，`xdp_inspect_project` 返回 `ladModules`，LAD POU 的校验已纳入 `ladderChecks`。
- 实测可行做法（已固化进 `_work/build/build_v2_motor_pou.py`）：
  1. 在空白 LAB 工程里用 `xdp_write_ladder_il` 写 POU 逻辑 IL 并 `xdp_compile_project`（保证拓扑/语法合法）；
  2. 读取 LAB 的 `plc1/ladmodules.xmd`，抽出 `<LadModuleInfo>`，改 `ID`/`Caption` 为目标 POU 名；
  3. 追加到目标工程 `plc1/ladmodules.xmd` 的 `</LadModuleInfos>` 前；
  4. 在目标工程 `plc1/poulist.xmd` 的 `<POUList>` 追加 `<POUInfo>`（`Name`、`ID`、`Type=Function`、`Language=LAD`、空 `ResultCode`）；
  5. 用 `xdp_write_ladder_il` 写 MAIN 并 `LD SM0 / Motor1()` 调用；编译校验。
- 实测结论：
  - `xdp_compile_project` 会真实校验非 MAIN 的 LAD 模块（把 `Motor1` 里 `DRVI` 改成非法参数后 `ok=false`、`ladderCheck="AllLadNodesCheck"`）。
  - 用 XML 移植的 LAD POU 在后续 MCP 写入（`xdp_write_ladder_il`/`xdp_upsert_global_vars`/`xdp_set_comments`）后**仍然保留**，`pouResults` 返回 `(Motor1, LAD, Function, true)`。
  - POU 内**可以**注入 type-25 行注释——前提是**只改 `plc1/ladmodules.xmd` 的对应 `<LadModuleInfo>`**（同步更新 `CompressLadNodes` 与 `CompressLines` 行号）；**不要**同时改 `plc1/ladnodes_instlist.xmd`（自建/空白工程里 instlist 只存 MAIN，若把 POU 行写进 instlist 且行号不对，会 `ErrLadderToIlTopology`）。V2.1.0 实测：`Motor1` 26 条 + `Motor2` 26 条行注释 + MAIN 53 条全部编译 OK（`ladmodules.xmd` 3 个模块、`ladnodes_instlist.xmd` 只 1 个 MAIN 模块）。原 `Motor1` 有 28 条，其中 2 条插在 `LD` 行与 `OR` 并联支路行之间导致模块 LadderToIL 失败，已删除并把支路说明并入上一行（2026-12-16 修正）。参考工程 `Motor0~7` 的 LAD 模块没有行注释，属参考程序风格，不是能力限制。
  - POU 内 `ResultCode` 保持空；XDPPro 打开/编译时按梯形图模块重新生成（参考工程存有编译后 asm，MCP 路径不写 asm 也能过编译）。
- 边界：无参数化 LAD FB；无 LAD POU 一键创建；POU 内部注释用 type-25 行注释（可由 `write_ladder_il(module=...)` 写入，注意不要夹在 `LD`/`OR` 之间）。

### 3.4 ST POU（`xdp_upsert_st_pou`）

- 可用：`IF/ELSIF/ELSE/END_IF`、`FOR`（配 D 变量）、`AND/OR/NOT`、`+ - * /`、比较、`:=` 赋值、读 X/Y/M/S/T/HM/HD/HSD/SM、写 Y/M/HM/HD/S；`ZRST(a,b)` 函数形式（位/字区）；`DINT#HD2010` 32 位访问；全局 FB 实例命名参数调用：
  - `tm(Enable := 条件, Circle := HD100, TimeBase := 100, QStatus => Mxx);`
  - `r(Clk := 信号, Q => Mxx);` / `f(Clk := ...)`
  - 输出 `QStatus => T6` 直接将 FB 输出写到定时器位（编译通过，见 `probe_tbit.py`）。
- 不可用：`TMR`、`LD/OUT/SET/RST/INC/DINC/DRVI/DRVA/ZRN/STOP`（均 `找不到POU`）；无函数内定时器/边沿声明（`R_TRIG(...)` 报 `无法直接调用FB，请声明变量`）；`T0 := 15` 类型不匹配；`M[500]`/`HD[2000]` 索引语法无效。
- 编码：注释 `//`、`(* *)` 可用；中文标识符不建议。

### 3.5 C POU（`xdp_upsert_c_pou`）

- 可用：任意 C 代码 + `static` 状态 + 全局变量/结构体；`#define SysRegAddr_*` 宏暴露对应区域数组（本次验证组合：`HD_D_HM_M`、`X_M_Y_T_HD`、`SM_HM_T_M_HD`、`T_M_S`、`X_M_Y_T`、`X_Y_M_T_HD_HSD_SM_HM` 等；宏须包含实际用到的所有区域，否则编译报未声明）。
- 运动指令：`classicalInst.h` 声明 `__A_DRVI/__A_DRVA/__A_STOP/__A_ZRN`，但签名为 `(BOOL EN, INT* ..., BOOL* STATUS)`，直接传字面量/临时变量会 `lvalue required`，且 `-99999999` 在 `INT` 下溢出；反汇编显示它们最终 `svc 1` 调用 `SysFuncAddr_*` 并写 `ParamAddr`，属于编译器内部 lowering，**不建议作为用户 C POU 的正式运动方案**（本次未采用，电机 POU 用 LAD 实现）。
- 定时器：可声明全局 `TMR_FB` 实例后 `TMR_FB_BODY(&inst)` 调用，需自行给 `Enable/Circle/TimeBase` 赋值并读 `QStatus`（本次 `MotorControl` 探针编译通过）。
- 中文：C 字符串/注释在 ARM GCC 下按 UTF-8 处理，HMI 显示 GBK 场景需自行转义（技能文档已有说明）。

### 3.6 编译与校验

`xdp_compile_project` 返回：
```json
{"ok":true,"plcModel":"XD5-60T6","hardware":"M3M4","gvtRuleErrors":[],
 "pouCompileCount":2,
 "pouResults":[{"name":"Motor1","pouType":"Function","language":"LAD","compileSuccess":true,"ruleError":"","compilerOutput":""}],
 "ladderCheck":"OK",
 "ladderChecks":[{"module":"梯形图","index":0,"result":"OK","ok":true},
                 {"module":"Motor1","index":1,"result":"OK","ok":true},
                 {"module":"Motor2","index":2,"result":"OK","ok":true}],
 "zeroGuiVerified":true}
```
- 检查范围：GVT 规则、全部用户 POU（ST 经 STToC+ARM GCC；C 经 ARM GCC；LAD 模块经节点/拓扑校验）、**全部 LAD 模块**的 LadderToIL 拓扑检查 + MAIN 语法/语义。
- 负向验证：在 `Motor1` 的 `LD X6` 与 `OR HM31` 之间插注释 → `ok=false, ladderCheck="ErrLadderToIlTopology (Motor1)"`，`ladderChecks[1].ok=false`（旧版只查 MAIN 会误报 `OK`）。
- 局限：
  - 错误定位粒度仍粗（`AllLadNodesCheck`/`EleOpSignErr`/`ParamErr` 无行号/节点）；模块级已能定位（`ladderChecks`）；ST 诊断有行列但格式是自定义字符串。
  - `xdp_write_ladder_il` 报 `IL Line N` 但节点映射偶有偏差（`NodeNotPlaced`）。
  - 不能导出生成 C / 反汇编 / 列表文件；不能做仿真或指令级验证。
  - 离线 `ok=true` 不代表硬件在线正确（脉冲参数、IO 组态、接线、极性仍需现场）。

### 3.7 性能实测

| 方式 | 实测 | 说明 |
|---|---|---|
| 单次 `cli xdp_doctor` | ~7.8s | worker 启动 + 引擎加载（`bootMs≈7.7s`） |
| 单次 `cli xdp_compile_project`（小工程） | ~10.9s（首次） | 之后编译本身约 2.3s |
| 单次 `cli xdp_read_ladder_il` | ~10.7s（首次） | 之后约 2.3s |
| 新 `cli batch`（doctor+inspect+compile） | **12.7s 总计** | 3 次工具调用共享 1 次启动 |
| 新 `cli batch`（inspect+compile） | 12.6s（首次 10.2s + 2.3s） | 调用越多优势越明显 |
| 常驻 `serve` | 首次连接同样 ~7.7s，之后每次请求 2~3s 级 | 适合 MCP 宿主 |
| 第四轮：会话工程缓存命中后 | 读 10~20 ms、编译 0.12~0.2 s、搜索 ~0.1 s、带保存改写 0.3~0.5 s | 同一 worker 内第二次起；结果 `projectCacheHit:true` |
| 第四轮：`inspect` 精简 / `read_ladder_il` 仅 IL | 12.7 KB / 7.7 KB（原 238 KB / 53 KB） | 按需开关全量 |

> 结论：**验证要批量做**。`cli batch` 已实现并验证；大结果用 `--json-out <file>` 落盘、`--quiet` 静默；后续 MCP 工具宿主应优先用 `serve`。本项目已提供 `_work/build/xdp_client.py::batch()`。

---

## 4. 本次（自动盖筒 V2.1）实测新增证据

1. `Motor1`/`Motor2` 两个 LAD Function POU 通过 XML 移植建立；MAIN 以 `LD SM0 / Motor1()`、`Motor2()` 调用；`xdp_compile_project` 返回 `ok=true, ladderCheck=OK, pouResults=[Motor1 LAD true, Motor2 LAD true]`。
2. type-25 行注释：可用 `xdp_write_ladder_il(module=...)` 的 `;` 行写入，或 ZIP 注入（**只改 `ladmodules.xmd`**）；MAIN 53 条 + Motor1 26 + Motor2 26 均编译 OK；若同时改 `ladnodes_instlist.xmd` 的 POU 模块行 → `ErrLadderToIlTopology`。注意：行注释不可夹在 `LD` 与 `OR` 并联支路行之间（原 Motor1 的 2 条已因此删除）。
3. 破坏 `Motor1` 内 `DRVI` 操作数 → 编译 `ok=false, ladderCheck=AllLadNodesCheck`，证明非 MAIN LAD 模块被真实校验。
4. `xdp_write_ladder_il` 写入 MAIN 不清除已存在的 POU 模块与 POUList 条目。
5. `xdp_write_ladder_il` 后 `xdp_read_ladder_il` 回读 602 节点/652 行；MAIN 标题注释注入 53 条成功。
6. C POU 中 `__A_DRVI` 链接成功但参数/溢出问题多；`__A_STOP` 同理；不采用。
7. ST 中 `tResetHold(..., QStatus => T6)` 直接写 T 位可编译；`T5/T6/T12` 可由 ST POU 读；S 位赋值 `S11 := TRUE` 可在 ST POU 内做（STL 步内调用）。
8. `xdp_upsert_global_vars` 返回 `variableCount=4` 但 `stCode` 中包含全部 GV；对 RT 无影响，属输出统计与实现不一致（待修）。

### 4.1 第三轮（V2.1.0 收尾：记录页 + 行注释往返 + 全模块校验）新增证据

9. `xdp_get_project_record`/`xdp_set_project_record` 读写“记录”页：写入 `Comment` 1509 字符（创建日期/创建人/版本/修改记录）、`DComment` 186 字符；`projectAuthor=ZengGan`、`projectVersion=2.1.0`、`projectDesc=自动盖筒 PLC 程序框架（XD5-60T6 + XD-E16YR）`、`projectSerial=AUTO-CAP-XD5-60T6`；后续 `set_comments`+`compile`+`write_ladder_il` 多次保存后仍保留。
10. `xdp_read_ladder_il(module='Motor1')`：76 节点 / 102 行（26 条 `;`）；`Motor2`：74 节点 / 100 行（26 条 `;`）；`MAIN`：602 节点 / 652 行（53 条 `;`）。读出的 `ilCode` 原样写回，回读逐字节一致、`ladderToIlValid=true`、编译 `OK`。
11. 行注释位置负向测试：`Motor1` 在 `LD X6` 与 `OR HM31` 之间插注释 → 读 `ladderToIlValid=false`，编译 `ok=false, ladderCheck="ErrLadderToIlTopology (Motor1)"`；删除并修正 `M1_COMMENTS` 后恢复 `OK`（`fix_motor1_comments.py`）。
12. `xdp_compile_project` 的 `ladderChecks` 对 3 个模块逐一返回 `OK`；`ladModules` 统计 MAIN 301 行/53 注释、Motor1 54 行/26 注释、Motor2 52 行/26 注释。
13. `cli xdp_get_project_record ... --quiet --json-out out.json`：stdout 为空、文件为有效 UTF-8 JSON；`cli batch ... --quiet --json-out` 同理。
14. `xdp_write_ladder_il` 对 `;` 行含 ASCII 逗号/`<>&` 的测试：XML 中逗号写为 `^*^`、尖括号/与号正确转义，回读与原文一致。

---

## 5. 后续改进路线图（MCP 侧）

### P0 — 直接影响工程交付可用性

1. **`xdp_upsert_lad_pou` / LAD 模块读写** — ✅ 完成（第四轮 2026-12-16）
   - ✅ `xdp_read_ladder_il`/`xdp_write_ladder_il` 已支持 `module`（MAIN/POU 名/索引），可读写任意已有 LAD 模块；`inspect` 返回 `ladModules`；`ladderChecks` 覆盖全部 LAD 模块；POU 行注释可用 `;` 行写入。
   - ✅ `xdp_upsert_lad_pou` 已提供（一键新建/更新 LAD POU + 可选 IL + comment + overwrite）。
   - ❌ 仍无 LAD POU `parameters`（形参）；LAB+XML 脚本保留作后备。
2. **写入副作用治理** — 🟡 部分完成
   - ✅ `xdp_write_ladder_il` 的 `;` 行内联直接落 type-25（读→改→写无损往返），不再必须外部 ZIP 注入；丢注释时显式告警；`xdp_patch_ladder_il` 小改不丢注释。
   - ❌ 仍无 `rowComments` 结构化参数 / `preserveRowComments` 合并选项（带 `;` 行即可保注释）。
   - ✅ 第四轮复测：模块组态/`plcdata` 模块段在 MCP 写入后不再丢失（旧结论已更正）；❌ 仍无 `xdp_set_module_config`/`xdp_set_io_config` 写组态工具。
3. **错误诊断细化** — 🟡 部分完成
   - ✅ `xdp_compile_project` 已用 `ladderChecks` 定位到模块（`ErrLadderToIlTopology (Motor1)`）。
   - ❌ 仍无节点/行号粒度；`xdp_write_ladder_il` 的 `NodeNotPlaced` 偏移；错误码分类未做。
3b. **快速定位/补丁** — ✅ 已完成（第四轮）：`xdp_search_project` + `xdp_patch_ladder_il`（dryRun）+ `xdp_inspect_project` 精简 + `xdp_read_ladder_il(includeNodes:false)`，改一个小项从“整份读写的 53 KB + 2 次启动”变为“0.1 s 搜索 + 0.3~0.5 s 补丁 + 编译”。
4. **事务式批量应用**
   - 提供 `xdp_apply_changes`（POU/GV/MAIN/注释/行注释一次提交、失败回滚或阶段校验），消除“写 A 清 B”的顺序陷阱；`xdp_build_project` 支持 LAD POU 与行注释。

### P1 — 能力补齐（减少“绕行”）

5. **ST 定时/边沿/运动友好化**
   - 支持函数内 `VAR` 声明 `TON/TMR_FB/R_TRIG/F_TRIG`（STToC 侧生成静态实例）或提供 `TMR(...)` 助手；输出可直接给 `T`/`M` 位。
   - 要么支持 ST 运动语法（安全封装），要么在文档明确“运动只在 LAD/C 专用接口”；提供 Motor LAD POU 模板生成器。
6. **参数化 Function/FunctionBlock 与 POU 调用传参**
   - MCP 写入 ST/C FB 参数区已被 `parameters` 支持，但 LAD 路径没有；补齐 LAD POU 的 `ParamVars` 与调用语法。
7. **读回与检查一致**
   - `xdp_inspect_project` 的 GVT 注释/变量映射修正（MCP-006）；LAD POU 信息补全；`registerCommentCount` 语义改为“去重后地址数”并注明库内历史条目。
8. **工程级 diff/校验/快照**
   - `xdp_diff_project`（两工程差异：LAD/IL/POU/GV/注释/组态）；`xdp_validate_project`（对比快照、检查未保存风险、校验关键地址复用/越界）。
9. **CLI 输出控制** — ✅ 已完成（2026-12-16）：`--json-out <file>`、`--quiet`（`cli <tool>` 与 `cli batch` 均支持）；`--pretty`/`--stop-on-error` 已有；`--timeout` 未做。

### P2 — 体验/健壮性/工程化

9b. **记录页/版本信息读写** — ✅ 已完成（2026-12-16）：`xdp_get_project_record`/`xdp_set_project_record` + `inspect` 返回 `record/projectInfo` + `prjinfo.xmd` 元数据跨保存保留，直接支持 SOP 5.4 修改记录。

10. **版本适配与自检**：`xdp_doctor` 输出 XDPPro 文件版本、STToC/CCompiler DLL 版本、已知兼容范围；反射字段缺失时给明确“不支持该 XDPPro 版本”而不是 `NullReference`。
11. **测试基线**：为 14 个工具建最小工程 fixture + 回归（含 LAD POU、ST FB、C POU、ZRST 跨区、Y10000 扩展、非法操作数），CI 跑 XDPPro 引擎可用时执行。
12. **文档/技能同步**：将本文 §2~§3 能力表、§5 清单、`MCP使用注意事项与效率复盘.md` §2 写入 MCP 仓库 README/SKILL；补“错误码→修复”对照表。
13. **多工程批处理**：`cli batch` 现为单进程顺序；可加 `--project` 分组/并行（不同 worker 进程），并对同一 `projectPath` 复用已加载工程（需处理保存语义）。
14. **结果 schema 稳定化**：统一 `ok/error/stage/errors[]/warnings[]`；`xdp_upsert_global_vars` 的 `variableCount` 与实际不一致修正；`xdp_compile_project` 增加 `generatedC`/`asmPath` 可选输出以利排查。

---

## 6. 推荐标准工作流（后续项目按此执行）

1. `xdp_doctor` / `xdp_list_models` → 确认环境与机型（可与后续步骤并进 `cli batch`，一次启动）。
2. 读参考工程/需求 → 先定架构（哪些逻辑进 ST/FB、哪些进 LAD POU、哪些留 MAIN；运动指令只放 LAD/C 专用口）。
3. 用 `_work/build/xdp_client.batch()` 组织一次提交：GV → POU（ST/C/LAD 模块）→ MAIN IL → 注释 → 编译 → 回读/内省。
4. 仅编译失败时才读完整错误，集中修；每次修改仍走一个 batch，不做“改一点调一次”。
5. 行注释最后注入（`ladmodules.xmd` 的 MAIN + 各 LAD POU 模块；不要给 `ladnodes_instlist.xmd` 写 POU 行）；任何后续 MCP 写入前必须先确认不会丢失（或重注入）。
6. 组态/脉冲参数/下载：留给 XDPPro GUI，交付说明写清人工步骤。
7. 现场验证：极性/限位/急停/回零/双手/停止/报警逐项试；记录结果再改程序。

---

## 7. MCP 仓库内对应位置

- 三批修改（均已提交到 `ZengGan/xinje-automation-mcp`）：
  - 第一轮：`src/XinjeXdp.McpServer/Program.cs`（`cli batch`）、`README.md`、`skills/xinje-automation/SKILL.md`。
  - 第三轮：`src/XinjeXdp.Worker/XdpEngine.cs`（记录页读写、prjinfo 保留、`module` 选择、`;` 行注释、全模块 `ladderChecks`、`ladModules`）、`src/XinjeXdp.McpServer/McpToolCatalog.cs`（`xdp_get_project_record`/`xdp_set_project_record`、`module` 参数说明）、`src/XinjeXdp.McpServer/Program.cs`（`--json-out`/`--quiet`）、`README.md`、`skills/xinje-automation/SKILL.md`。
- 本文档与 `MCP使用注意事项与效率复盘.md` 已同步复制到 `xinje-automation-mcp/docs/`。
- 后续修改 MCP 时，请按 `MCP使用注意事项与效率复盘.md` §5 的登记表逐条更新状态，并回填本文 §5 的完成情况。
