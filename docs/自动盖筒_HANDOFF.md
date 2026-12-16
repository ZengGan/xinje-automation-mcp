# 交接文档 — 自动盖筒 PLC 项目 + 信捷 MCP（下一对话直接读这份）

> 生成：2026-12-16 20:50 左右
> 适用对象：接手本项目的下一个对话 / 工程师
> 一句话：**MCP 已可用并稳定（19 个 PLC 工具、回归 58 项 + 冒烟 11 项全过）；`自动盖筒.xdp` 为 V2.1.0 框架（电机逻辑在 LAD POU、记录页已按 SOP 写好、编译通过）；快速改程序的通用方法在 `skills/xinje-xdp-fast-edit/SKILL.md`。**

---

## 1. 交付物清单（在哪、是什么、是否最新）

| 文件 | 说明 | 状态 |
|---|---|---|
| `自动盖筒.xdp` | **主交付工程** V2.1.0（XD5-60T6 + XD-E16YR 框架） | MD5 `bfcaa4fcdf8dd62fa649711dfaf5148a`，27205 B |
| `_work/build/自动盖筒_V2.1.0_motorPOU_行注释_记录_发布快照.xdp` | 主工程快照（与主工程逐字节相同） | 同上 |
| `_work/build/自动盖筒_V1.0框架_发布快照.xdp`、`自动盖筒_V1.0_纯梯形图备份.xdp` | V1.0 纯梯形图版本（回退用） | MD5 `43DA7145…` |
| `_work/build/自动盖筒_原始空白.xdp` | 空白起始工程 | — |
| `docs/交付说明.md` | V2.1.0 交付说明（内容/校验/人工步骤/SOP 问题） | 已更新 |
| `docs/ARCHITECTURE.md` | 程序架构、软元件表、地址分区、状态机、复位时序、待确认项、§7.1 记录与版本 | 已更新 |
| `docs/IO_SPEC.md` | 用户 I/O 清单（权威） | — |
| `docs/SOP_requirements_and_issues.md` | SOP 可执行要求 + 20 条 SOP 问题/矛盾 | — |
| `docs/reference_patterns.md` | 参考程序模式提取 | — |
| `docs/xinje_toolchain_notes.md` | 信捷工具链/指令实测笔记 | — |
| `docs/MCP使用注意事项与效率复盘.md` | 踩坑 + MCP-001~025 登记表 + 第四轮结论 | 已更新 |
| `docs/MCP能力边界与改进路线图.md` | MCP 能力边界/性能/P0~P2 路线（部分标为已完成） | 已更新 |
| `docs/MCP效率复盘与第四轮优化.md` | 耗时拆解、实测数据、第四轮改动清单 | 新增 |
| `docs/skills/xinje-xdp-fast-edit/SKILL.md` | 通用“快速改程序”技能（工作区留档，源在 MCP 仓库） | 新增 |
| **`docs/HANDOFF.md`** | 本文件 | 新增 |
| MCP 仓库 `ZengGan/xinje-automation-mcp` | 代码 + docs + skills + `tests/` 回归脚本 | 最新提交 `007c824`（另有未提交的边界修复，见 §5） |

## 2. 工程现状（`自动盖筒.xdp` V2.1.0）

- 3 个梯形图模块：`梯形图`(MAIN) 301 行 / 53 条行注释；`Motor1` 54 行 / 26 条；`Motor2` 52 行 / 26 条；`ladnodes_instlist.xmd` 只含 MAIN 53 条。共 6543 条软元件注释条目（去重 212 个地址）。
- `xdp_compile_project`：`ok=true`、`ladderCheck=OK`、`ladderChecks` 3 模块全 OK、`pouResults=[Motor1 LAD true, Motor2 LAD true]`。
- 回读：MAIN 602 节点 / 652 行 IL（53 条 `;`）；Motor1 76 节点 / 102 行；Motor2 74 节点 / 100 行；全部 `ladderToIlValid=true`。
- 记录页（PLC1-记录）：`Comment` 1509 字符（创建日期 2026年12月15日 / 创建人 ZengGan / 当前版本 V2.1.0；含 V1.0.0、V2.1.0 两条修改记录）；`DComment` 186 字符；`prjinfo.xmd`：作者 ZengGan、版本 2.1.0、描述、序列号 AUTO-CAP-XD5-60T6。
- 版本号：V2.1.0（`V<主>.<功能>.<修复>`）；V1.0.0=2026-12-15 建框架；V2.1.0=2026-12-16 电机 POU + 记录页 + 行注释修正。
- **尚未做的功能**（需要现场/工艺输入）：上料/盖筒主工艺/下料的具体步序（现为定时占位）、X10~X24 气缸感应分配（13 点待确认）、定位 DRVA 目标表、花样机完整握手；XD-E16YR 模块组态与脉冲参数需 XDPPro GUI 配一次；未做硬件在线下载/试机。

## 3. 待确认输入（下个对话若继续工艺开发，先问这些）

1. 12 vs 13 个气缸感应点：13 个机构名但写“12 只”；具体地址分配。
2. 原点定义：X26/X27、X30/X31 只有正/负限位，无原点开关；是撞负限位回零（现方案）还是加原点/用 ZRN？
3. 按钮/急停/气压极性：X3 急停按常闭（ON=正常）、X25 按 ON=报警（现方案），现场是否一致。
4. 停止语义：X1 停止是“完成当前循环后停”（现方案）还是立即停。
5. X6/X7 脚踏：现按“手动点动电机1正/反转”处理，还是流程前进/后退？
6. KA/原机/花样机（Y10~Y13、X34~X37）握手时序；YV1~YV17 与气缸动作对应表；X25 报警等级；分期付款地址（SOP 附件 HD800~896 与机械手区重叠）。

## 4. MCP 最新状态（`ZengGan/xinje-automation-mcp`）

- 最新提交：`1b23d46`（docs sync）；功能提交 `007c824`（fast-edit toolkit、session project cache、lean inspect、row-comment guards、fast-edit skill）、`12c0cd3`（tests + 边界修复）、`46ffae1`（README 测试章节）。
- 边界修复（`12c0cd3`，`XdpEngine.cs` +122 行，已提交推送并经测试）：
  - 未知模块（`read_ladder_il`/`patch_ladder_il`）→ 明确报错 + 返回 `availableModules`（原静默返回 0 节点/“无匹配”）；
  - 空 IL 写（清空模块）→ 返回 `commentRowCount=0` + `note`、清网格（原 KeyNotFound 崩溃）；
  - `upsert_lad_pou`：`overwrite=false` 对已存在 POU 明确报错且不改 IL；重名 MAIN（`梯形图`）报错；名字长度/首字符校验；（修了 `ReadZipText` 路径分隔符查找 bug）；
  - `search_project`/`patch_ladder_il` 非法正则、非法 scope → 友好错误；
  - `zip` 条目名归一化 `\` → `/`（.NET Framework）。
- PLC 工具（19 个）：`xdp_doctor`、`xdp_list_models`、`xdp_create_project`、`xdp_inspect_project`、`xdp_upsert_structs`、`xdp_upsert_global_vars`、`xdp_upsert_c_pou`、`xdp_upsert_st_pou`、`xdp_delete_pou`、`xdp_read_ladder_il`、`xdp_write_ladder_il`、`xdp_set_comments`、`xdp_compile_project`、`xdp_get_project_record`、`xdp_set_project_record`、`xdp_upsert_lad_pou`、`xdp_search_project`、`xdp_patch_ladder_il`、`xdp_build_project`。HMI 工具 9 个（`tw_*`）未在本次工作范围内。
- 关键行为：
  - `cli <tool>` 冷启动 ≈10 s（引擎加载 ~7.1 s）；`cli batch`/`serve` 摊薄；**会话内工程缓存**：同 worker 第二次起读 10~20 ms、编译 0.12~0.2 s、搜索 0.1 s、带保存改写 0.3~0.5 s（结果字段 `projectCacheHit`）。
  - `inspect_project` 默认精简 ~13 KB（不含全量软元件注释/节点）；`read_ladder_il` 可 `includeNodes:false`（MAIN 53 KB→7.7 KB）；大结果 `--json-out <file>`、`--quiet`。
  - 行注释（type-25）：`;` 行随 IL 读写往返无损；**不能夹在 `LD` 与 `OR`/`ORI` 之间**（写时预检拒绝）；整份重写丢注释会告警 `rowCommentsDropped`/`rowCommentWarning`；小改用 `xdp_patch_ladder_il`。
  - `prjinfo.xmd` 字段跨 MCP 保存保留（引擎会重置，MCP 快照/回写）；`configmodule/*` 与 `plcdata` 模块段实测保留（旧文档“会清 ModuleData”已更正）。
  - 仍缺：`xdp_set_module_config`（组态写入）、LAD POU 形参、`xdp_diff_project`/`xdp_validate_project`、节点级错误定位、GVT 注释字段错位（MCP-006/016）。
- 构建：`dotnet build XinjeAutomationMcp.sln -c Release --no-restore`（源在 `D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp`；产物在 `src\XinjeXdp.McpServer\bin\Release\net8.0\xinje-xdppro-mcp.exe`，测试脚本默认找它）。
- Git：仓库 `https://github.com/ZengGan/xinje-automation-mcp`，分支 `main`；本机 repo-local 代理 `http://127.0.0.1:7897`、凭据已在 Windows 凭据管理器（勿用 `git credential fill`；`git push` 可直接用，stderr 的 "To https://..." 是正常输出非失败）。
- 测试（在 MCP 仓库 `tests/`，已提交并推送；工作区 `_work/perf/` 有副本）：`xdp_regression.py`（自建 fixture，**58 项全过**，约 3~4 min；`--keep` 保留临时工程）、`xdp_smoke.py --project <xdp>`（复制工程冒烟，**11 项全过**；任意 `.xdp` 可用）。详见 `tests/README.md`。最近一次实测：回归 58/58、冒烟 11/11（2026-12-16 20:4x，XDPPro 3.8.2，XD5-60T6）；重复验证：`repro_r1b.py` 读→写→编译 8 连跑 0 失败、`test_write_reliability2.py` 10 连跑 0 失败、`serve` 模式 4 项冒烟通过（tools/list 19、search/patch/record、退出码 0）。

## 5. 下个对话建议的第一批动作

1. （已完成，可直接跳过）本轮末尾已提交并推送 `12c0cd3`/`46ffae1`/`1b23d46`；下次对话只需在改动 MCP 后重跑 `python tests\xdp_smoke.py --project "D:\AAAprojiect\自动盖筒\自动盖筒.xdp"` 与 `python tests\xdp_regression.py` 确认全绿。
2. 要改本工程：读 `skills/xinje-xdp-fast-edit/SKILL.md`，按 Playbook 用 `search → patch(dryRun) → patch+compile → readback`；不要把整份 652 行 IL 重写当默认手段。
3. 要补工艺：先向用户确认 §3 的 6 类输入，再按 `ARCHITECTURE.md` §7 + `IO_SPEC.md` 补 MAIN 的 STL 步序（或新 LAD POU），改完编译 + 记录页追加一条（日期/修改人/版本/内容）+ 快照。
4. 若继续完善 MCP：优先级见 `docs/MCP能力边界与改进路线图.md` §5（写组态工具、`diff/validate`、节点级诊断、`rowComments` 结构化参数、LAD POU 形参）。

## 6. 常用命令（复制即用）

```powershell
$exe='D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp\src\XinjeXdp.McpServer\bin\Release\net8.0\xinje-xdppro-mcp.exe'
$proj='D:\AAAprojiect\自动盖筒\自动盖筒.xdp'

# 编译校验
& $exe cli xdp_compile_project (@{projectPath=$proj} | ConvertTo-Json) --quiet --json-out compile.json

# 搜符号 / 预演补丁 / 应用
& $exe cli xdp_search_project (@{projectPath=$proj; pattern='M1002'} | ConvertTo-Json) --pretty
& $exe cli xdp_patch_ladder_il (@{projectPath=$proj; module='Motor1'; dryRun=$true; replacements=@(@{from='TMR T103 K5 K100'; to='TMR T103 K8 K100'})} | ConvertTo-Json -Depth 5) --pretty

# 记录页
& $exe cli xdp_get_project_record (@{projectPath=$proj} | ConvertTo-Json) --pretty

# 跑测试（在仓库目录）
python tests\xdp_smoke.py --project $proj
python tests\xdp_regression.py

# 重新构建 MCP
cd 'D:\AAAprojiect\信捷MCP测试\xinje-automation-mcp'; dotnet build XinjeAutomationMcp.sln -c Release --no-restore
```

Python 解释器：`C:\Users\Gan\.dsh\dsh-runtimes\dsh-next-primary-runtime\dependencies\python\python.exe`。
所有 MCP 调用注意：**中文参数别走 PowerShell 内联**，用 UTF-8 JSON 文件 + `@file`（`_work/build/xdp_client.py` 的 `batch()` 已处理）。

## 7. 关键历史（为什么是现在这样）

- 12-15：V1.0 框架（741 行 IL/14 GROUP/57 标题注释/212 注释）→ 12-16 V2.1.0（电机逻辑封装 LAD POU `Motor1`/`Motor2`；注意 POU 行注释 26+26，不是 28+26 —— `Motor1` 原先 2 条注释夹在 `LD`/`OR` 之间导致模块 Ladder→IL 校验失败，已删除并合并到上一行；编译工具补了全模块 `ladderChecks`）。
- 第三轮 MCP：记录页读写（`xdp_get/set_project_record`）、`module` 读写 LAD POU、`;` 行注释往返、全模块校验、`--json-out/--quiet`。
- 第四轮 MCP：`search_project`/`patch_ladder_il`/`upsert_lad_pou`、会话缓存、精简输出、注释预检与告警、计时字段。
- 完整复盘：`docs/MCP效率复盘与第四轮优化.md`、`docs/MCP使用注意事项与效率复盘.md`（MCP-001~025）。
- 工作区 `_work/perf/` 是本轮探针与测试脚本（含 `regression_suite.py` 旧版、`final_regress.py`、`measure*.py` 等，可留档/可清理）；`_work/pou/`、`_work/build/` 是第三轮及更早的构建/探针；正式构建脚本：`_work/build/build_v2_motor_pou.py`、`_work/build/main_il_v2_edit.py`、`_work/pou/fix_motor1_comments.py`、`_work/pou/update_record_text2.py`、`_work/pou/final_verify.py`。

## 8. 不能用错的东西（红线）

- 不要用旧仓库 `jkdodin2003/...`；只用 `ZengGan/xinje-automation-mcp`。
- 不要为了“验证一条猜测”新建一堆工程；先用能力表/搜索/`dryRun` 定位，再在**一个 batch**里改+编译。
- 不要整份重写 IL 后又手工 ZIP 注入注释；带 `;` 行即可。`Motor1` 的注释位置禁则是硬约束。
- 不要在 `plc1/ladnodes_instlist.xmd` 里给 POU 模块写行（只 MAIN）；POU 行注释只在 `ladmodules.xmd`。
- `prjinfo.xmd` 的工程信息只通过 `xdp_set_project_record` 改，不要手改后让 MCP 保存。
- 改工程前先复制快照（`自动盖筒_V2.1.0_…快照.xdp` 已有）；改完必须 `compile` 全绿再交付。
- 交付里始终写清“未做硬件在线下载/试机”和“XD-E16YR 需 GUI 组态”。
