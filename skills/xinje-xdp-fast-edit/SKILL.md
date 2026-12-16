---
name: xinje-xdp-fast-edit
description: Fast, low-risk editing of existing Xinje XDPPro PLC projects (.xdp) through the xinje-xdppro-mcp tools: read/search/patch ladder logic, create LAD POUs, retime/rename/rewire, keep row comments and record page intact, and verify with the native compiler. Use for any day-to-day modification of an existing PLC program (not greenfield generation), regardless of company SOP.
---

# 用 xinje-xdppro-mcp 快速修改 XDPPro 程序（工程实践版）

面向已经在跑的设备程序（`.xdp`）：加一段逻辑、改定时/速度/地址、重命名、把电机逻辑搬进 POU、补注释与修改记录、改完验证。
目标：**一次启动、一次读、一次改、一次编译校验**；避免“改一点调一次”的 10 秒启动税，也避免把整份梯形图塞进上下文。

> 本技能不绑定任何公司 SOP。凡涉及“修改记录/版本号”，按你所在团队的规范填写；本技能只负责“怎么把它安全、快速地落到工程里”。

---

## 0. 先记住 4 个数字（决定所有工作方式）

| 事实 | 实测（XDPPro 3.8.2，XD5） | 对你的意义 |
|---|---|---|
| 每次 `cli <tool>` 冷启动 | 约 **10 s**（其中引擎加载 `bootMs≈7.1 s`） | 一次调用只做一件事最亏；用 `cli batch` 或 `serve` |
| 每次调用重开工程（无缓存） | 约 **2.2~2.5 s** | 同一批调用里反复读/编译会重复付费；引擎现已做会话内工程缓存 |
| 引擎缓存命中后的单次调用 | 读 10~20 ms、编译 0.12~0.2 s、搜索 ~0.1 s、带保存的改写 ~0.3~0.5 s | 改完立即编译校验几乎“免费” |
| 输出体积 | `inspect` 全量 238 KB；`read_ladder_il` MAIN 含节点 53 KB，只要 IL 7.7 KB | 只取要用的；大结果落盘 `--json-out` |

**一句话：把一次修改做成一个 batch：读→(预演)→改→编译→回读，一次进程搞定；读用精简输出。**

```powershell
$exe = 'D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp\src\XinjeXdp.McpServer\bin\Release\net8.0\xinje-xdppro-mcp.exe'
& $exe cli batch '@calls.json' --pretty --json-out result.json      # 推荐
& $exe cli xdp_search_project '@args.json' --quiet --json-out s.json # 大结果落盘
```

`calls.json` 格式：`[{"tool":"xdp_...","args":{...}}, ...]`；加 `--stop-on-error` 出错即停。
持久宿主（MCP stdio）用 `serve`，第一次请求付一次启动，之后每次 0.1~0.3 s 级。

结果里的计时字段：`workerMs`（本次操作总耗时）、`openMs`（首次打开工程耗时，缓存命中后不出现）、`saveMs`（保存耗时）、`projectCacheHit`（true=直接复用已打开工程）。**汇报问题先看这三个数，再判断是引擎慢还是方案绕。**

---

## 1. 修改前：30 秒摸清工程（不要 dump 全部）

```json
[
  {"tool":"xdp_inspect_project","args":{"projectPath":"D:\\proj\\设备.xdp"}},
  {"tool":"xdp_search_project","args":{"projectPath":"D:\\proj\\设备.xdp","pattern":"TMR T1"}},
  {"tool":"xdp_search_project","args":{"projectPath":"D:\\proj\\设备.xdp","pattern":"M20"}}
]
```

`xdp_inspect_project` 默认返回精简视图（约 13 KB）：PLC 型号/寄存器范围、结构体、GV、POU 列表、`ladModules`（模块名/行数/注释行数）、`record`（记录页）、`projectInfo`、**前 40 条软元件注释样本**。只有需要全量注释时才加 `"includeRegisterComments": true`；需要节点坐标时才加 `"includeLadderNodes": true`。

`xdp_search_project` 是最快的入口：一次搜索覆盖
- 所有梯形图模块的指令与行注释（返回 `module` + IL 行号 + 文本，kind=`instruction`/`rowComment`）
- ST/C POU 源码、POU 名
- 软元件注释（`X14:压筒底上下_感应` 这种）
- 记录页/下载信息（`recordComment`/`recordDComment`）

参数：`pattern`（子串或 `regex:true` 正则）、`scope`=`all|ladder|pou|comments|record`、`module` 过滤单个模块、`maxResults`。
典型问题“M20 在哪里用/被谁置位”一次 0.1 s 回答，不用读 650 行 IL。

命名提示：`xdp_inspect_project` 的 `mainLadder` 只含 MAIN；要看某个 POU 的梯形图用 `xdp_read_ladder_il(module="Motor1")`，看所有模块用 `ladModules`。

---

## 2. 选择正确的修改工具（决策表）

改旧工程前先复制原件。对照归档点表时在 inspect 或 search 传 `projectCommentsOnly: true`，避免把原厂系统注释也算作用户点位。对照 IL 时只忽略独立的行注释，保留 `GROUP;0`、`ANDMEP;1` 等指令末尾的附加索引。原厂转换会丢失这类索引。带索引的整段重排会被拒绝，相同 IL 会返回 `unchanged: true` 并跳过保存。

仅写步进、分组和 POU 说明时优先使用 [xdp_document_ladder](../../docs/旧工程行注释与离线验证.md)。它需要新输出路径，限无 prjhashs.xmd 的单 PLC 压缩梯形图。遇到不支持的工程格式，应保留原件并用原厂编辑器处理。

| 场景 | 用什么 | 关键点 |
|---|---|---|
| 改定时器预设/速度/一个地址/一条指令操作数 | **`xdp_patch_ladder_il`** | 支持 plain/regex、每次替换可限 `count`、`dryRun:true` 先看变更行；自动保存并回读校验 |
| 重命名一个软元件（如 X6→X16 全区） | `xdp_patch_ladder_il` 多次替换，或 `xdp_search_project` 找全后再 patch | 注意只替换**操作数**，别误伤注释文本；先 dryRun 看行 |
| 在既有模块里插入/重排大段逻辑 | `xdp_read_ladder_il(includeNodes:false)` → 改 `ilCode` → `xdp_write_ladder_il` | 必须原样保留返回的 `;` 注释行；整份重写会清掉该模块旧行注释（结果会报 `rowCommentsDropped`/`rowCommentWarning`） |
| 新建一个 LAD Function POU | **`xdp_upsert_lad_pou`** | 一次完成建模块+登记 POU+写 IL+保存；之后 `xdp_write_ladder_il(module=...)` / `xdp_patch_ladder_il(module=...)` 继续改 |
| 新建 ST / C POU | `xdp_upsert_st_pou` / `xdp_upsert_c_pou` | ST 不能写 `TMR/LD/OUT/SET/RST/DRVI/STOP`；运动/定时器逻辑优先放 LAD POU 或 MAIN |
| 批量写注释 | `xdp_set_comments` | 键名大写归一；不破坏 POU |
| 写修改记录/版本 | `xdp_get_project_record` / `xdp_set_project_record` | `comment`（日常工作记录）、`dComment`（下载信息）、`projectAuthor/projectVersion/projectDesc/projectSerial`；`prjinfo.xmd` 字段跨后续保存保留 |
| 从零建工程 | `xdp_create_project` 或 `xdp_build_project`（可带 `mainLadderIl`，支持 `;` 行） | `build_project` 不接受 LAD POU；需要 LAD POU 时建完再 `xdp_upsert_lad_pou` |
| 删除 POU | `xdp_delete_pou`（LAD POU 会同时移除其梯形图模块） | 删前确认没有 `LD SM0 / POU名()` 调用残留 |

### 2.1 `xdp_patch_ladder_il` 用法（首选小改）

```json
{"tool":"xdp_patch_ladder_il","args":{
  "projectPath":"D:\\proj\\设备.xdp",
  "module":"Motor1",
  "dryRun":true,
  "replacements":[
    {"from":"TMR T103 K5 K100","to":"TMR T103 K8 K100"},
    {"from":"DRVI K-99999999 HD1026 HD1022 Y0 Y2","to":"DRVI K-99999999 HD1026 HD1022 Y0 Y2","count":1}
  ]}}
```

- `module` 省略=MAIN；也可传模块名（`Motor1`）或索引。
- 输出 `changedLines:[{line,before,after}]`（最多 120 行）先给你看；`dryRun:false` 时写入并返回 `ladderToIlValid`、`readbackIl`。
- 同一替换多次命中时用 `count` 限制；`regex:true` 时 `from` 是 .NET 正则。
- **改完紧接着 `xdp_compile_project`** 验证；一般一次 batch 里完成。
- 不要用它改行注释文本（用 patch 改 `;` 行也行，但注意别造成“注释紧邻 OR 行”，引擎会拒绝）。

### 2.2 读-改-写（大改/插入逻辑）

```json
[
 {"tool":"xdp_read_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","module":"Motor1","includeNodes":false}},
 {"tool":"xdp_write_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","module":"Motor1","ilCode":"<在返回的 ilCode 上修改，保留所有 ; 行>"}},
 {"tool":"xdp_compile_project","args":{"projectPath":"D:\\proj\\设备.xdp"}}
]
```

要点：
- `includeNodes:false` 让 MAIN 从 53 KB 降到 7.7 KB；节点只在需要坐标时取（如做注释行号映射）。
- 返回的 `ilCode` 是**规范 IL**：`GROUP`/`GROUPE`、`LD/LDI/LDP/LDF/AND/ANI/OR/ORB/ANB/MPS/MPP/TMR/...`；`;` 行是行注释（type-25）。
- `xdp_write_ladder_il` 是**整模块替换**：`;` 行请原样带上（可增删改）；否则该模块旧行注释会被清掉（结果会明确给出 `rowCommentsDropped`）。
- 行注释字符：ASCII 逗号写进 XML 会变 `^*^`；`< > &` 会被转义；回读自动还原，所以读写往返通常是稳定的。
- 写入是原子的（先解析/布局校验再落盘）；失败时旧文件不变，返回 `errors`（`IL Line N ('原文'): ErrCode`）。

### 2.3 新建 LAD POU（`xdp_upsert_lad_pou`）

```json
{"tool":"xdp_upsert_lad_pou","args":{
  "projectPath":"D:\\proj\\设备.xdp",
  "name":"Feeder",
  "pouType":"Function",
  "comment":"上料功能（占位）",
  "ilCode":";上料 POU\nLD SM0\nOUT M960\n;动作完成\nLD M960\nOUT M961"}}
```

- 模块不存在时：自动追加空 `LadModuleInfo` + `POUInfo`（名字唯一、ID 顺延），引擎重开后再走同一套 IL→梯形图布局写 `ilCode`，保存、回读、返回 `ladderToIlValid/nodeCount/readbackIl`。
- 已存在时默认**更新**（`existed:true`）；`overwrite:false` 则不改动。
- MAIN 里调用：`LD SM0` + 下一行 `Feeder()`（或裸名 `Feeder`，引擎自动补 `()`）——写在 `mainLadderIl` 或 `xdp_patch_ladder_il` 里即可。
- 新建后**必须编译**：`xdp_compile_project` 会逐个模块返回 `ladderChecks`。
- 旧的“LAB 工程 + XML 移植”脚本仍可用，但已无必要。

---

## 3. 梯形图 IL 速查（只用已验证的写法）

| 目的 | 写法 | 备注 |
|---|---|---|
| 线圈/触点 | `LD X0` / `LDI X1` / `LDP X2` / `LDF X3` / `AND` / `ANI` / `OR` / `ORI` | 比较触点 `LD>= HD100 K10`、`LD<> D0 D2` 可用 |
| 自锁启停 | `LD X0` / `OR M10` / `ANI X1` / `OUT M10` | 多分支 `OR` 紧跟 `LD` 行；**行注释不能夹在两者之间** |
| 定时器 | `LD 条件` / `TMR T5 K30 K100` | 三操作数：编号、预设、时基（100=100ms、10=10ms、1=1ms）；两操作数会自动补 `K100`；条件行不能省 |
| 数据 | `MOV K10 D100` / `DMOV` / `ZRST D0 D10` / `INC` / `SUB` | 位地址（HM/M）不能作 `MOV` 目标（会 `EleOpSignErr`），用 `SET/RST` |
| 运动 | `DRVI K±99999999 HD1020 HD1022 Y0 Y2` / `DRVA` / `STOP Y0 K0|K1` / `ZRN` | LAD/Main 才支持；ST 不支持 |
| 步进 | `GROUP` / `GROUPE`、`STL S10` … `STLE`、`SET S11` / `RST S11` | 步进内可 `LD SM0 / 步POU()` |
| 调用 POU | `LD SM0` / `Motor1()`（或裸名 `Motor1`） | **没有 `CALL`** |
| 注释 | `;任意文本`（单独一行） | 成为 type-25 行注释。写后要复开并比对 |

常见拒绝码与修法：

| 报错 | 原因 | 修法 |
|---|---|---|
| `IL Line N ('MOV K1 HM3'): EleOpSignErr` | 位软元件当字用 | 改 `SET/RST HM3` 或写 `M`/`D` |
| `OpNumErr` / `ParamErr` | 操作数个数/类型不符（如 `DRVI K1 X0 Y0` 少参数） | 对照上面运动行格式 |
| `NodeNotPlaced` | 某行无法落到网格（常是上一行结构坏了/分支不平衡） | 修复上一行结构，再看 `errors` |
| `ErrLadderToIlTopology (模块名)` | 该模块 Ladder→IL 失败；**最常见原因：注释行夹在 `LD` 与 `OR/ORI` 之间**，其次分支不平衡 | 去掉/移动该注释；看 `ladderChecks` 定位模块 |
| `AllLadNodesCheck` | 模块级语义检查失败（老工程/旧语义） | 读 `ladderChecks` 找模块；用 `patch` 小改，不要整份重写来“修” |
| `ST：无法直接调用FB` / `找不到POU` | ST 里没声明 FB 实例，或用了梯形图专用指令 | 在 GV 加 `TMR_FB/R_TRIG/F_TRIG` 实例；运动放 LAD |
| `ST：[Line,Col] InvalidVar (名称)` | ST 函数里直接写了自己的 POU 名（它没有返回值变量） | 改为对 M/D/Y 赋值，或声明输出参数 |

---

## 4. 行注释（type-25）的 5 条铁律

1. **位置**：行注释必须单独成行、写在它说明的整条支路（含所有 `OR` 分支）之前。**绝不能夹在 `LD` 行与其 `OR`/`ORI` 行之间**——会让整个模块 Ladder→IL 校验失败（`ladderToIlValid=false`），而某些旧版编译只看 MAIN 会误报 `OK`。写之前可先想一遍；写之后 `xdp_compile_project` 的 `ladderChecks` 会逐模块检查。
2. **整份重写**：`xdp_write_ladder_il` 以 IL 为唯一来源，没带 `;` 行就等于删注释；结果里的 `rowCommentsDropped`/`rowCommentWarning` 是提醒，不阻止保存。
3. **小改**：用 `xdp_patch_ladder_il` 不会丢其它行的注释（它读全量 IL 再写回）。
4. **字符**：注释文本里避免 ASCII 逗号（会变 `^*^`，回读能还原但 XDPPro GUI 里显示成 `^*^`）；中文标点 `、` 没问题。允许 `∧ ¬ →` 等符号（XDPPro 会存成 `?`，仅显示层问题）；避免 XML 特殊字符（`< > &` 会被转义/还原）。
5. **`;` 行不等于程序逻辑**：`xdp_search_project` 会把 `rowComment` 作为匹配类型返回，可以用它确认注释是否到位。

---

## 5. 一个修改任务的正确顺序（标准 Playbook）

**场景 A：小改（改定时器/速度/地址/单条指令）**

```
1. batch: inspect_project（精简） + search_project（要改的符号）→ 看清在哪个模块、哪一行
2. batch: patch_ladder_il(dryRun:true) → 看 changedLines 是否就是目标行
3. batch: patch_ladder_il(应用) + compile_project + read_ladder_il(module, includeNodes:false)
4. 只看 compile 的 ok/ladderCheck/ladderChecks + readback 中改动行的文本
5. 需要时：set_project_record 追加修改记录；最后 snapshot 备份
```

**场景 B：加一段逻辑/重排**

```
1. read_ladder_il(module, includeNodes:false) → 拿到完整 IL（含 ; 行）
2. 本地编辑 IL（建议脚本/文本替换，不手改 600 行）
3. write_ladder_il(module, 新 IL) → 结果看 ok/commentRowCount/rowCommentsDropped
4. compile_project → 看 ladderCheck + ladderChecks（每个模块）
5. read_ladder_il 回读确认（ladderToIlValid=true、关键行在）
```

**场景 C：电机/工艺逻辑抽出成 POU**

```
1. read_ladder_il 找到要搬的梯级范围
2. upsert_lad_pou(name="Motor1", ilCode="...", comment="...")  # 新 POU 一次成形
3. patch_ladder_il / write_ladder_il 在主程序原位置替换为 `LD SM0 / Motor1()`
4. compile_project（pouResults + ladderChecks 全绿）
5. 旧逻辑确认已删除（search_project 找残留地址/定时器）
```

**场景 D：新建工程（保留给新项目）**

`doctor → list_models → create_project → build_project(...)`（或逐步 upsert）→ `compile_project`；之后按需 `upsert_lad_pou`。

每个场景结束时做一次**交付快照**：把 `.xdp` 复制为带版本日期的备份文件（如 `设备_V2.1.0_20261216.xdp`），并在记录页写清版本/日期/修改人/内容。

---

## 6. 记录页与版本（通用做法，不依赖具体 SOP 格式）

- 记录页（XDPPro 工程栏→记录）三块：**日常工作记录**→`comment`；**下载信息**→`dComment`；**PLC 信息**（创建日期/名称）→只读。项目级信息（作者/版本/描述/序列号）在 `prjinfo.xmd`。
- 用 `xdp_set_project_record` 写；`appendComment` 追加一条新记录，最省事。
- **`prjinfo.xmd` 的工程信息会被 XDPPro 保存重置为默认值**；MCP 在打开时快照、保存后回写，所以用 MCP 写的字段能跨后续保存保留；但**不要绕过 MCP 手工改 `prjinfo.xmd` 后再用 MCP 保存**（会被快照覆盖），要用 `xdp_set_project_record` 改。
- 版本号建议（通用语义，可按公司规则替换）：`V<主>.<功能>.<修复>`；加功能升功能位，修 bug 升修复位，改架构/换机型升主版本。
- 记录内容建议 4 要素：**日期 + 修改人 + 程序版本 + 改了什么/影响哪些模块**；能用 `search_project` 验证的尽量写可验证项（例如“T103 由 0.5s 改 0.8s”）。
- 验证：`xdp_get_project_record` 读回 `comment`、`dComment`、`projectInfo`，确认写入成功再保存快照。

---

## 7. 编译与验证（不要只信 `ok:true`）

```json
[
 {"tool":"xdp_compile_project","args":{"projectPath":"D:\\proj\\设备.xdp"}},
 {"tool":"xdp_read_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","module":"Motor1","includeNodes":false}}
]
```

- 判据：`ok:true`、`ladderCheck:"OK"`、`ladderChecks` 每项 `ok:true`、`pouResults[*].compileSuccess:true`、`gvtRuleErrors:[]`。
- `ladderCheck` 失败时带模块名（如 `ErrLadderToIlTopology (Motor1)`）；`ladderChecks` 逐模块给结果。`pouResults` 含 `ruleError`/`compilerOutput`（ST 有行列号）。
- 模块多/工程大时，编译校验很快（实测 0.12~0.2 s，缓存命中后）；**别省这一步**。
- 编译通过只是离线检查：硬件在线（IO 接线、极性、回零方向、速度、脉冲参数）仍需下载前核对。XDPPro 的模块组态（`plc1/configmodule/*`、`ConfigDatas`）在 MCP 写入后**已验证保留**，但新工程仍要在 XDPPro GUI 配一次扩展模块/脉冲参数。
- 参考工程（旧版本生成）出现 `AllLadNodesCheck` 时，不一定是 MCP 弄坏：先看 `ladderChecks` 与 `pouResults`；用 `patch_ladder_il` 做最小改动再编译对比。**不要**为排查一个模块去整份重写。

---

## 8. 效率复盘：哪些事浪费时间（避坑清单）

1. **一次调用只做一步**：每个 `cli` 10 s 启动。把 read/inspect/search/patch/compile 合成一个 batch；或直接用 `serve`。这是最大头（占比 ~80% 的等待）。
2. **在同一个 batch 里反复读同一工程**：引擎已做会话工程缓存（`projectCacheHit:true` 后读 10~20 ms）；但**不要**在同一 batch 里用外部脚本改文件后指望引擎看到——缓存按文件长度+mtime 校验，外部改动会触发重开，没问题；但若在两批之间用别的工具改了文件，下一批会重新打开（正确行为）。
3. **把 `inspect_project` 全量输出贴进对话**：238 KB→上万 token。用精简默认值 + `search_project`；需要全量时 `--json-out` 落盘用脚本筛。
4. **先大改再编译**：小步 patch → 编译 → 回读最快；大改一次性写完也只需一次编译，但出错定位难（看 `errors` 的 `IL Line N`）。
5. **在“架构路线”上反复探**：先用 `xdp_doctor` 确认能力，再按本技能决策表选工具，不要重复验证 ST/C 能不能写运动指令、能不能写 `TMR` 这些已知会失败的路径。
6. **手工做 XML 移植/行号计算**：现在 `upsert_lad_pou`、`write_ladder_il(module=...)`、`patch_ladder_il` 已覆盖；还手动改 ZIP 只应在工具明确不支持时做（如批量改注释/模块组态）。
7. **忽略输出里的提醒字段**：`rowCommentsDropped`、`rowCommentWarning`、`hint`、`errors` 都是省时间的信息；先读它们。
8. **用命令行内联中文 JSON**：PowerShell 引号/编码极易坏。把 JSON 写 UTF-8 文件，用 `@file`；Python 脚本用 `_work/build/xdp_client.py` 这种封装（`batch()`）。
9. **改完不留快照**：一次大改前先复制 `.xdp` 备份；改完 `xdp_compile_project` 通过再覆盖正式文件（或先在工作副本上改）。
10. **没看 `workerMs/openMs/saveMs` 就猜慢**：现在每个结果都有；10 s 是启动税，2 s 是重开工程（现在缓存后没有），0.3 s 是保存——用数字定位，不要凭感觉。

---

## 9. 和 XDPPro GUI 的分工

| 事项 | 用 MCP | 用 XDPPro GUI |
|---|---|---|
| 梯形图/ST/C 逻辑、注释、记录页、版本信息 | ✅ | 也可，但慢 |
| 新建 POU、重命名、批量替换 | ✅ | 不便 |
| 扩展模块/IO 组态、脉冲/轴参数、通讯配置 | 读得出（`configmodule/*` 保留），写无工具 | ✅ 首次配置一次 |
| 在线下载、监控、仿真、强制 | ❌ | ✅ |
| 打开校验/看梯形图外观 | 读 IL/节点 | ✅ 目视检查 |

推荐流程：MCP 完成 90% 的编辑+编译校验 → XDPPro 打开一次目视/在线验证 → 下载 → 记录页写“已验证/下载日期”。避免“MCP 改一点→GUI 看一眼→MCP 再改一点”的往返。

---

## 10. 快速参考（复制即用）

```jsonc
// 1) 看清工程（精简）
[{"tool":"xdp_inspect_project","args":{"projectPath":"D:\\proj\\设备.xdp"}}]

// 2) 找符号
[{"tool":"xdp_search_project","args":{"projectPath":"D:\\proj\\设备.xdp","pattern":"TMR T5"}}]

// 3) 小改（先预演再应用，同批编译）
[
 {"tool":"xdp_patch_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","module":"Motor1","dryRun":true,"replacements":[{"from":"TMR T103 K5 K100","to":"TMR T103 K8 K100"}]}},
 {"tool":"xdp_patch_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","module":"Motor1","replacements":[{"from":"TMR T103 K5 K100","to":"TMR T103 K8 K100"}]}},
 {"tool":"xdp_compile_project","args":{"projectPath":"D:\\proj\\设备.xdp"}}
]

// 4) 读-改-写
[
 {"tool":"xdp_read_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","includeNodes":false}},
 {"tool":"xdp_write_ladder_il","args":{"projectPath":"D:\\proj\\设备.xdp","ilCode":"<完整 IL，保留 ; 行>"}},
 {"tool":"xdp_compile_project","args":{"projectPath":"D:\\proj\\设备.xdp"}}
]

// 5) 新建 LAD POU
[{"tool":"xdp_upsert_lad_pou","args":{"projectPath":"D:\\proj\\设备.xdp","name":"Feeder","ilCode":";上料\nLD SM0\nOUT M960"}}]

// 6) 写修改记录
[{"tool":"xdp_set_project_record","args":{"projectPath":"D:\\proj\\设备.xdp","appendComment":"------------------------------2026年12月16日------------------------------Gan\n【V2.1.1】2026年12月16日 修改人：Gan\nT103 由 0.5s 调整为 0.8s（Motor1 POU）；已编译验证。","projectVersion":"2.1.1","projectAuthor":"Gan"}}]
```

**完成定义（DoD）**：`compile ok=true` + `ladderChecks` 全 OK + 回读 `ladderToIlValid=true` + 关键行/注释在 + 记录页已写 + 快照已存。做到这 6 条再交付。
