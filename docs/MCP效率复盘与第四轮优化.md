# MCP 效率复盘与第四轮优化（2026-12-16）

> 对象：`xinje-automation-mcp`（`xinje-xdppro` 19 个 PLC 工具 + `xinje-touchwin` 9 个 HMI 工具）
> 环境：XDPPro 3.8.2_20261106，XD5-60T6，工程 `自动盖筒.xdp`（V2.1.0，3 个梯形图模块 / 652+102+100 行 IL）
> 关联文档：`MCP使用注意事项与效率复盘.md`（踩坑 + MCP-001~020 登记表）、`MCP能力边界与改进路线图.md`

---

## 1. 结论先行

**这几轮耗时的大头不是“改程序”，是“等待引擎启动 + 反复重新打开工程 + 大 JSON 往返 + 为了验证一条假设而新建工程”。**

| 耗时来源 | 实测 | 占比判断 | 第四轮处理 |
|---|---|---|---|
| 每次 `cli` 冷启动（Worker + XDPPro 引擎加载） | **≈10 s/次**，其中 `bootMs≈7.1 s` | 单次调用任务的 ~80% | 无法消除（引擎自身启动）；用 `cli batch`/`serve` 摊薄；已加 `workerMs` 显示 |
| 每次调用重新解包 + `plc.Open()` 打开工程 | **≈2.2~2.5 s/次** | 大批量调用时叠加明显 | **已加会话内工程缓存**：同一 worker 内第二次起 `projectCacheHit:true`，读 10~20 ms、编译 0.12~0.2 s |
| 大 JSON 输出 | `inspect` **238 KB**（`registerComments` 181 KB + `nodes` 45 KB）；`read_ladder_il` 53 KB（IL 仅 6.8 KB） | 上下文/token 成本高，易触发截断后重复调用 | `inspect` 默认精简 12763 B；`read_ladder_il` 可 `includeNodes:false` → 7740 B |
| 探针式试错（每验证一个假设建一个 `.xdp`、单独编译） | `_work` 下累计 **326 个 `.xdp`、325 个 `.py`、498 个 `.json`** | 历史最大浪费（V2.0 POU 阶段 ~3.5 h 只验证了“哪些路不可行”） | 工具层补齐 `search_project`/`patch_ladder_il`/`upsert_lad_pou`，把“探针”变成“一步操作”；并写进技能决策表 |
| 整份重写 IL 丢行注释 → 再次注入/再编译 | 一次 `write_ladder_il` 曾把 MAIN 注释 107→54、instlist 53→0；后续反复 ZIP 注入 | 每次重写后都要“补注释+重编译”的隐藏成本 | `;` 行保留 + `patch_ladder_il` 小改不清注释 + 丢注释时**显式告警** `rowCommentsDropped` |
| 错误诊断模糊 → 反复试 | 旧版非 MAIN 模块错误只给 `AllLadNodesCheck`；`Motor1` 一条注释位置错误被掩盖到 `read_ladder_il` 才暴露 | 高（数轮排查） | 全模块 `ladderChecks`、模块名定位；写 IL 时**预检拒绝**“注释紧跟 OR 行”（MCP-018 硬约束） |
| 手算行号/ZIP 注入 | `inject_rows.py` 先读回节点→算行号→改 XML→重编译 | 高（每次改注释都要） | 不再需要：`;` 行直接写；`read_ladder_il(includeNodes:false)` 不需要节点 |

**一句话**：把 10 s 启动税摊薄（batch/serve），把 2.2 s 重开降为 0（缓存），把 238 KB 输出降到 13 KB（精简），把“整份重写 + 注释重注入”改为“定向补丁”（patch 0.3 s），把“试探”改为“搜索定位”（search 0.1 s）。改一个定时器从“两次 CLI（~23 s）+ 人工算行号”变成“一个 batch（~10 s 首次 / ~3 s 缓存）”。

---

## 2. 分阶段复盘：时间到底花在哪

### 2.1 第一轮（V1.0 框架，12-15 14:56~16:37，约 100 min）

- 解包 SOP/BOM/参考程序、摸 MCP 工具、搭 741 行 IL，实际交付时间合理。
- **浪费点**：MCP 只有 `cli <tool>` 单次调用，每次 8~11 s；验证“写 IL→编译→回读”三次调用 ≈30 s。→ 第一轮修：`cli batch`。

### 2.2 第二轮（V2.0/V2.1 电机 POU，16:40~20:15，约 215 min）

- 目标只是“把电机逻辑封进 POU”，但花了 3.5 h，其中**主线交付不到 40 min**，其余都在验证架构路线：
  - ST 能不能写 `TMR`/运动？→ 不能（MCP-004/007）。
  - C POU 能不能调 `__A_DRVI`？→ 参数是 `INT*`、溢出，不可用（MCP-007）。
  - 全局 FB 实例方案？→ 可编译但和梯形图互操作麻烦。
  - LAD POU 能不能建？→ 没有工具，最后用 LAB+ZIP 移植（MCP-013）。
- **根因**：不是 MCP 慢，是**验证方式碎片化**：每个假设新建一个工程、单独编译、单独读回，每次都付 10 s 启动 + 多次 2.2 s 重开；且没有“先查能力边界文档再试”的纪律。
- **教训**（已写入技能 §8）：先用 `xdp_doctor` + 能力表定位，再选工具；一个 batch 里同时验证多个点；能力边界写下来（本轮之前已写）。

### 2.3 第三轮（记录页 / LAD 模块读写 / 全模块校验，12-16 下午）

- 实现了 16 个工具，并修了 `Motor1` 注释位置导致的 LadderToIL 失败。
- **浪费点**：
  - 为找“记录页字段”做了 20+ 次单工具探测（`plcInfo` 是值类型、`prjinfo.xmd` 被保存重置、`ProjectMesSave` 探针）——每次 10 s。
  - `inspect` 输出 238 KB，多次贴进对话；`read_ladder_il` 全带 45 KB 节点。
  - `write_ladder_il` 无法只改一行，逼着整份重写 → 丢注释 → 再注入。
- → 本轮（第四轮）用缓存、精简输出、patch、search、预检把这三类成本去掉。

### 2.4 第四轮实测（本轮，12-16 18:00~）

| 场景 | 改前 | 改后 |
|---|---|---|
| 读 MAIN IL（batch 首调） | 10.0 s（含启动+重开） | 9.9 s（启动+重开 ~2.45 s）；**同批第二次起 17 ms** |
| 单次 `compile`（缓存后） | 2.38 s | **0.12~0.2 s** |
| 改一个定时器（patch 含保存+回读） | 2× CLI ≈ 23 s（且整份重写） | 首次 batch ~10.3 s；缓存后 **0.37~0.52 s** |
| 搜一个符号 | 需 `inspect` 238 KB 或 `read_ladder_il` 53 KB 后人工找 | **`search_project` 0.09 s / 0.9 KB** |
| 新建一个 LAD POU | 手工 LAB+XML 移植（~30 min 脚本 + 多轮编译） | `upsert_lad_pou` 一次调用 12.5 s（含写 IL+保存+回读；其中启动 9.7 s，真正工作 ~3 s） |
| `inspect` 完整度 | 238 279 B（全量） | 12 754 B（默认精简，含 `ladModules`/`record`/`projectInfo`/注释样本）；需要全量时显式开关 |

> 计时字段已加入每个结果：`workerMs`（本次调用耗时）、`openMs`（首次打开耗时）、`saveMs`（保存耗时）、`projectCacheHit`（是否命中会话工程缓存）。**汇报/诊断慢问题时先看这 4 个数。**

---

## 3. 第四轮 MCP 改动清单

代码：`src/XinjeXdp.Worker/XdpEngine.cs`、`src/XinjeXdp.McpServer/McpToolCatalog.cs`、`README.md`、`skills/xinje-xdp-fast-edit/SKILL.md`（新增）、`skills/xinje-automation/SKILL.md`（链接新技能）、`docs/`。

| 项 | 说明 |
|---|---|
| `xdp_search_project`（新） | 全工程搜索：所有梯形图模块的指令与行注释（带模块名+IL 行号）、ST/C POU 源码、软元件注释、记录页；`pattern` 子串或 `regex`；`scope=all|ladder|pou|comments|record`；`module` 过滤；`maxResults`；返回 `byKind` 统计 |
| `xdp_patch_ladder_il`（新） | 单模块定向 find/replace：`replacements:[{from,to,regex?,count?}]`；`dryRun` 只列变更行；写后保存+回读校验；自动处理行注释（读全量 IL 再写回，不丢其它行注释）；被 `LD/OR` 注释预检保护 |
| `xdp_upsert_lad_pou`（新） | 新建/更新 LAD Function/FunctionBlock POU：ZIP 层追加空模块 + `POUInfo`（ID 顺延、名称校验），引擎重开后用同一套 IL→梯形图布局写入 `ilCode`，保存并返回 `ladderToIlValid/nodeCount/readbackIl`；支持 `comment`、`overwrite` |
| 会话内工程缓存 | `OpenProjectInternal` 按“路径+长度+mtime”缓存已打开 PLC；同 worker 连续调用免 2.2~2.5 s 重开；保存后刷新缓存戳；`build_project` 复开校验、`upsert_lad_pou` 回读、`set_project_record` 回读使用 `forceReload:true` 保证真回读 |
| 输出精简 | `inspect` 默认不含 `registerComments`（改 `registerCommentSample` 40 条 + 计数）与 `mainLadder.nodes`；`includeRegisterComments`/`includeLadderNodes`/`includeLadder` 可按需打开；`read_ladder_il` 新增 `includeNodes`；大结果可 `--json-out` |
| 行注释安全 | `write_ladder_il` 预检：`;` 行紧跟 `OR`/`ORI` 行 → 直接拒绝并给修改建议（MCP-018）；整份重写丢注释 → `rowCommentsDropped`/`rowCommentWarning`（MCP-019） |
| 计时/诊断 | 所有结果 `workerMs`；打开工程的工具 `openMs`；写入工具 `saveMs`；缓存命中 `projectCacheHit` |
| 文档 | README（19 个 PLC 工具、性能实测、快速改程序入口）、新技能 `xinje-xdp-fast-edit/SKILL.md`、主技能链接、本报告 |

---

## 4. 审阅发现的其他问题（本轮未全部修，已登记）

| 编号 | 问题 | 现状/影响 | 建议 |
|---|---|---|---|
| A1 | `xdp_write_ladder_il` 失败时**不修改工程**，但也不做备份；成功时直接覆盖原文件 | 无 `.bak`，误操作只能靠外部快照 | 可选参数 `backup:true` 自动在同目录生成 `.bak`（下一轮） |
| A2 | 重建流程依赖 `_work/build/build_v2_motor_pou.py` 的 LAB 步骤（`lab_m1.xdp` 等），但 `upsert_lad_pou` 已验证可替代；旧脚本未改 | 重建仍可行（已同步 M1 注释）；但两条路径并存易混 | 把 build 脚本的 POU 创建段切到 `upsert_lad_pou`（V2.2 时做） |
| A3 | `xdp_inspect_project` 的 `pous[*].stCode` 中 FB 实例注释错位（MCP-006/016），`variableCount` 不准 | 仅展示层 | 修 GVT 字段映射（未做） |
| A4 | 参考工程（3.8.0b 生成）在 3.8.2 下编译报 `AllLadNodesCheck` | 不是 MCP 引入（`ladderChecks` 各模块 OK、8 个 POU 编译 OK）；是旧工程兼容问题 | 文档已注明；不建议用 MCP 整份重写旧工程来“修” |
| A5 | 错误定位仍无“行号→节点坐标”精确映射（`NodeNotPlaced` 偶发） | 复杂拓扑错误仍要人工试 | 下一轮：在 `read_ladder_il` 返回 row 后由调用方换算；或 `write_ladder_il` 返回可解析的逐行映射 |
| A6 | `ModuleData`/模块组态：本轮复测确认 `plc1/configmodule/*`、`plcdata.xmd` 的 `BDModuleData/EDModuleData/ConfigDatas/GBOX_4G/PLCSerial3` 在 `write_ladder_il`/`upsert_st_pou`/`delete_pou`/`upsert_global_vars`/`set_comments` 后**逐字节保留**（旧文档“写操作会清 ModuleData”应更正为仅“GUI 组态的扩展模块仍无 MCP 写入工具”） | 已更正 | 仍然没有组态写入工具（需 GUI 一次） |
| A7 | 无 `xdp_diff_project`/`xdp_validate_project` | 改前改后对比靠人读 | 下一轮可用 `search_project`+`patch dryRun` 部分替代 |

---

## 5. 使用方式（本轮后的最短路径）

```powershell
$exe='D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp\src\XinjeXdp.McpServer\bin\Release\net8.0\xinje-xdppro-mcp.exe'
# 1) 搜符号（0.1s，缓存后）
& $exe cli xdp_search_project '@s.json'
# 2) 预演补丁
& $exe cli xdp_patch_ladder_il '@p_dry.json'
# 3) 一个 batch：应用补丁 + 编译 + 回读
& $exe cli batch '@edit.json' --pretty --json-out out.json
```

完整方法、决策表、错误码对照、行注释铁律见 **`skills/xinje-xdp-fast-edit/SKILL.md`**（本仓库 `skills/xinje-xdp-fast-edit/` 同步一份）。
