# tests — xinje-xdppro-mcp 回归与冒烟测试

两个纯 Python（仅标准库）脚本，默认通过共享的 `xdp_session.py` 调用 `xinje-xdppro-mcp.exe serve`，覆盖 initialize、tools/list 和 tools/call，不需要真机、不需要连接 PLC。

## 1. 自包含回归：`xdp_regression.py`

```powershell
python tests\xdp_regression.py
# 指定构建产物 / 保留临时工程：
python tests\xdp_regression.py --exe <path\to\xinje-xdppro-mcp.exe> --keep
```

- 在**临时目录**里自建 fixture 工程：`xdp_create_project(XD5-60T6)` → `xdp_build_project`（MAIN 20 行 IL、5 条 `;` 行注释、6 条软元件注释、1 个 GV）→ `xdp_upsert_lad_pou(Motor1)`。
- 覆盖 69 项断言：读 MAIN/POU、`includeNodes`、行注释往返、`LD`/`OR` 注释预检、整份重写丢注释告警、`patch`（dryRun/应用/次数限制/多替换/正则/无匹配/POU 模块）、`search`（各 scope/大小写/截断/非法正则/非法 scope）、`upsert_lad_pou` 生命周期（空建→填充→overwrite=false→改类型→删除→非法名/重名）、`compile` 逐模块 `ladderChecks`、破坏模块被按名检出、记录页/`prjinfo` 持久、精简/全量 `inspect`、会话缓存、空 IL 清模块、未知模块报错。
- 本轮约 83 秒。建包与常规读写共用一个会话，故障注入和独立副本检查使用新会话。新增保存注释过滤、删除后缓存、索引保护与行注释副本检查。
- **不会修改任何已有工程**；结束自动清理临时目录（`--keep` 例外）。

## 2. 针对已有工程的冒烟：`xdp_smoke.py`

```powershell
python tests\xdp_smoke.py --project "D:\proj\设备.xdp"
```

- 复制给定 `.xdp` 到临时目录后操作，**原文件不动**（脚本末尾校验 MD5 一致）。
- 检查数随模块数变化：打开+精简 inspect、复制件编译 `OK`、记录页/工程信息可读、逐模块回读 `ladderToIlValid=true`、MAIN IL 相同写入跳过保存并检查文件摘要、行注释条数不变、往返后编译 `OK`、`search` 有命中。
- 适合在新环境/新版本 XDPPro/新工程上快速确认 MCP 没坏；任意 `.xdp` 都能跑。

## 3. 什么时候跑

| 场景 | 跑哪个 |
|---|---|
| 改完 `XdpEngine.cs` / `McpToolCatalog.cs` / `Program.cs` 后 | 两个都跑 |
| 换 XDPPro 版本 / 换机器 | 两个都跑 |
| 接到一个新现场工程，先用 MCP 改它之前 | `xdp_smoke.py --project <该工程>` |
| 加新工具后 | 在 `xdp_regression.py` 末尾按 `R编号` 追加断言 |

## 4. 已知假阳性/注意点

- `cli batch` 的顶层 `ok=false` 只表示“有某个调用失败”。回归脚本里刻意放了失败用例（非法正则、`overwrite=false`、未知模块、注释预检、空 IL 丢注释告警），所以**不要用 batch 顶层 `ok` 当总判据**，看脚本里的逐项 `PASS/FAIL`。
- 失败用例必须配“状态未被破坏”的断言（例如 R2 拒绝写后回读 IL 必须与写前一致），否则只验证了报错、没验证安全。
- `--keep` 会打印保留的临时目录，便于现场复现；默认清理。
- 传 `--cli-batch` 仍可逐批冷启动，核对跨进程落盘结果。默认 stdio 模式适合频繁回归。
