---
name: xinje-automation
description: Headless workflow for building and verifying Xinje XDPPro PLC (.xdp: Ladder/C/ST/RETAIN) and TouchWin HMI (.txp: TD/TG/TM multi-screen projects) using xinje-xdppro and xinje-touchwin MCP tools.
---

# Xinje PLC + HMI Headless Engineering Workflow

Use this skill whenever generating, editing, compiling, or auditing Xinje XD/XL/XG/XDH PLC programs (`.xdp`) and TouchWin TD/TG/TM/TH HMI projects (`.txp`).

## 1. Environment Check First

Before generating any project:
1. Call `xdp_doctor` (PLC) and `tw_doctor` (HMI) to confirm local `XDPPro` and `TouchWin` installations, ARM GCC compiler, and panel template paths.
2. Call `xdp_list_models` / `tw_list_panels` to normalize customer ordering suffixes (e.g. `XDH-60T4-E` -> `XDH-60T4`; `TD765` / `TD` -> `TG60\TG765` `800x480`).

## 2. Xinje PLC Best Practices (`xinje-xdppro`)

- **Fixed Modbus & HMI Addressing**: Map HMI-facing variables to low fixed `D` / `HD` addresses (`D80+`, `D100+`, `D200+`) or retentive `HD` tables (`HD100+`, `HD200+`) via `mapAddress`. Preserve PLC factory network (`IsAuto`) and serial settings unless explicitly requested.
- **16-Bit Word Alignment for C Structs Shared with HMI**:
  - In XDPPro C (`arm-none-eabi-gcc`), `BOOL` is `1` byte (`alignof = 1`) and `STRING(N)` is `struct { char STR[N+1]; }` (`alignof = 1`).
  - Whenever a struct field will be read/written directly by HMI (`DisAscEx`, `ChineseInputEx`, `DisPLCEx`), use `INT` (`2` bytes) instead of `BOOL` and ODD `STRING(N)` capacities (e.g. `STRING(21)` = `22` bytes = `11` words, `STRING(25)` = `26` bytes = `13` words) so **every member starts on an even 16-bit word offset (`D[k]` / `HD[k]`)**.
- **Explicit GBK Byte Literals in C Code**:
  - If writing Chinese literals inside C POUs that will be displayed on TouchWin (`CP936`/`GBK`), prefer octal/hex GBK escapes (`"\300\356..."`) so C string memory is 100% independent of the host OS UTF-8/ANSI compiler codepage.
- **Ladder Timer (`TMR`) Syntax**:
  - Xinje XD/XDH `TMR` takes 3 operands (`TMR T0 K50 K100`, where `K100` = 100ms timebase). `xdp_write_ladder_il` automatically normalizes 2-operand `TMR T0 K50` to `TMR T0 K50 K100`.
  - Prefer rising-edge start pulses (`LDP X0` / `ORP M0`) so manual stop (`ANI X1` / `ANI M1`) never immediately restarts if a software monitor bit stays `1`.
- **Mandatory Verification**: Always confirm `xdp_compile_project` reports `ok: true`, `pouResults[*].compileSuccess: true`, and `ladderCheck: "OK"`.
- **Batch Calls Instead of One-Shot CLI**: Every standalone `cli <tool>` pays ~8-11s worker/XDPPro bootstrap. For edit→compile→readback loops use `cli batch "@calls.json"` (or persistent `serve`); add `--json-out <file>`/`--quiet` for large results; see `docs/MCP使用注意事项与效率复盘.md` for write-order side effects (ladder IL write clears ModuleData; row comments must be carried as `;` lines), ST POU limits, and the MCP-001~020 issue registry.
- **Row Comments (type-25)**: `xdp_read_ladder_il` returns `;`-prefixed row comments inside `ilCode`; `xdp_write_ladder_il` writes them back losslessly (an ASCII comma becomes `^*^`). A comment row must NOT sit between an `LD` row and its parallel-branch `OR`/`ORI` row — that breaks the whole module's native Ladder→IL conversion (`ErrLadderToIlTopology`). Put comments on their own line before the complete rung.
- **LAD POU Modules**: `xdp_read_ladder_il` / `xdp_write_ladder_il` accept `module` (`MAIN` default, LAD POU name like `Motor1`, or index); `xdp_inspect_project` lists `ladModules`. Creating a new LAD POU still requires the LAB+Xml transplant workflow (no `xdp_upsert_lad_pou` yet).
- **Project Record / Version (SOP 5.4)**: use `xdp_get_project_record` / `xdp_set_project_record` to read/write the PLC1 `记录` tab (`comment` = 日常工作记录, `dComment` = 下载信息) and `prjinfo.xmd` fields (`projectAuthor`, `projectVersion`, `projectDesc`, `projectSerial`, `plcProjectMesVersion`). `prjinfo.xmd` meta is snapshotted on open and restored after every save, so it survives later MCP writes. Write date (xx年xx月xx日), creator/modifier, version (`V<major>.<minor>.<patch>`) and change content in `comment`.
- **Compile Verification**: `xdp_compile_project` now returns `ladderChecks: [{module,index,result,ok}]` for every LAD module; require `ok: true`, all `ladderChecks[*].ok: true`, `ladderCheck: "OK"`, and `pouResults[*].compileSuccess: true`.

## 2.5 Fast Editing of Existing Projects

For day-to-day edits of an existing `.xdp` program (patch a timer/address, add a rung, extract logic into a LAD POU, write the record page), follow the companion skill **`skills/xinje-xdp-fast-edit/SKILL.md`** (Chinese, engineer-oriented). It covers the 10-second bootstrap tax, batch/caching, output-size control, `xdp_patch_ladder_il` / `xdp_upsert_lad_pou` / `xdp_search_project`, row-comment rules (never put a `;` comment between `LD` and its `OR/ORI` branch), and the finish checklist (compile + ladderChecks + readback + record + snapshot).

## 3. Xinje TouchWin HMI Best Practices (`xinje-touchwin`)

- **Driver Selection**: Never leave the default `x_net` driver in blank templates when targeting Modbus RTU/TCP. `tw_create_project` and `tw_build_project` configure `xinje_xd` on `COM1 PLC口` (`19200, 8, Even, 1, station=1`) and/or `xinje_xd_modbustcp` on Ethernet (`192.168.6.6:502, station=1`).
- **Dual-Port Consistency**: Match `defaultPort` (`"serial"` vs `"ethernet"`) to the field wiring, or generate separate Serial and Ethernet `.txp` deliverables from the same screen layout JSON.
- **Chinese PinYin & Permission Gating**:
  - Use `"type": "string_input"` with `"allowChinese": true` and word-aligned `wordLength` for GBK operator names/remarks (automatically binds `SysWindow 60007 + 60008`).
  - Combine TouchWin native `"passwordLevel": 1..9` (`adminPassword` -> `PSB60` / `SysScreen 60001`) with PLC-side role state (`D104 = 0/1`) for strict Visitor vs Admin isolation.
- **Mandatory Verification**: Always run `tw_verify_project` (embedded automatically in `tw_build_project`) to confirm `checksumsValid: true`, `roundTripMismatches: 0`, and `errors: []`.
