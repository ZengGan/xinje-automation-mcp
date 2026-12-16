using System.Text.Json;
using System.Text.Json.Nodes;

namespace XinjeXdp.McpServer;

public static class McpToolCatalog
{
    public sealed record ToolDef(string Name, string Action, string Description, JsonObject InputSchema);

    public static readonly IReadOnlyList<ToolDef> Tools = BuildTools();

    public static ToolDef? FindTool(string name) =>
        Tools.FirstOrDefault(t => string.Equals(t.Name, name, StringComparison.Ordinal));

    private static IReadOnlyList<ToolDef> BuildTools()
    {
        return new List<ToolDef>
        {
            new(
                "xdp_doctor",
                "doctor",
                "Inspect the local Xinje XDPPro installation, headless zero-GUI engine readiness (MainWindowHandle == 0), loaded instruction count, 555-model PLC catalog count, and ARM GCC / Clang cross-compiler toolchains.",
                Schema(new JsonObject(), Array.Empty<string>())
            ),
            new(
                "xdp_list_models",
                "list_models",
                "Search and list supported Xinje PLC models in XDPPro (XD1/XD2/XD3/XD5/XDM/XDC/XDH/XL1/XL3/XL5/XLM/XG, etc.). Automatically normalizes hardware suffix variants such as 'XDH-60T4-E' -> 'XDH-60T4'. Set includeRegisters=true to inspect CPU architecture and register ranges (D, HD, M, HM, SD, SFD, X, Y) for the best match.",
                Schema(new JsonObject
                {
                    ["query"] = Prop("string", "Optional model name or keyword filter, e.g. 'XDH-60T4-E', 'XD5', 'XL5E'."),
                    ["series"] = Prop("string", "Optional series prefix filter, e.g. 'XDH', 'XD5', 'XD3'."),
                    ["limit"] = Prop("integer", "Maximum models to return (default 40, max 555)."),
                    ["includeRegisters"] = Prop("boolean", "If true, inspect CPU hardware arch and device register ranges for the top matched model.")
                }, Array.Empty<string>())
            ),
            new(
                "xdp_create_project",
                "create_project",
                "Create a new Xinje XDPPro (.xdp) project headlessly (zero GUI) for a target PLC model (e.g. 'XDH-60T4' or 'XDH-60T4-E', auto-normalized to XDPPro catalog model).",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path for the output .xdp project file."),
                    ["model"] = Prop("string", "Target Xinje PLC model, e.g. 'XDH-60T4', 'XDH-60T4-E', 'XD5-32T4'."),
                    ["overwrite"] = Prop("boolean", "Overwrite existing .xdp file if present (default true).")
                }, new[] { "projectPath", "model" })
            ),
            new(
                "xdp_inspect_project",
                "inspect_project",
                "Headlessly open an existing .xdp project file and return structured metadata: PLC model, CPU arch, register ranges, user STRUCTs, Global Variable Tables, IEC POUs (C/ST/LAD), MAIN Ladder IL, all Ladder modules (`ladModules`: index/caption/rowCount/commentRowCount), the PLC1 `记录` tab (`record`), `projectInfo` (prjinfo.xmd meta), and a compact register-comment sample. Output is deliberately compact (~13 KB): the full register-comment map (6543 entries, ~180 KB) is omitted unless `includeRegisterComments=true`, and MAIN ladder node coordinates are omitted unless `includeLadderNodes=true`. Use `xdp_search_project` / `xdp_read_ladder_il` for targeted lookups instead of dumping everything.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file to inspect."),
                    ["projectCommentsOnly"] = Prop("boolean", "Count and sample only saved PLC1 register comments, excluding vendor defaults. Combine with includeRegisterComments to get the map."),
                    ["includeRegisterComments"] = Prop("boolean", "Include the full registerComments map (default false; sample of 40 is returned)."),
                    ["includeLadder"] = Prop("boolean", "Include MAIN Ladder IL (default true)."),
                    ["includeLadderNodes"] = Prop("boolean", "Include mainLadder.nodes coordinates (default false; IL only).")
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_upsert_structs",
                "upsert_structs",
                "Create or update IEC 61131-3 user STRUCT data types in an .xdp project headlessly. Provide either structured `structs` or raw `stCode` (`TYPE ... STRUCT ... END_STRUCT END_TYPE`). Note: Xinje IEC strings use parentheses `STRING(20)` (in C: `_STRING_20` with `.STR[21]`); `STRING[20]` is auto-normalized to `STRING(20)` in structured mode.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["tableName"] = Prop("string", "Target user struct table name (default '用户数据类型表')."),
                    ["replaceAll"] = Prop("boolean", "If true, replace all existing structs in the target table; if false (default), merge by struct name."),
                    ["stCode"] = Prop("string", "Optional raw IEC ST TYPE...END_TYPE block."),
                    ["structs"] = new JsonObject
                    {
                        ["type"] = "array",
                        ["description"] = "Structured list of user STRUCT definitions.",
                        ["items"] = new JsonObject
                        {
                            ["type"] = "object",
                            ["properties"] = new JsonObject
                            {
                                ["name"] = Prop("string", "Struct type name, e.g. 'BorrowRecord'."),
                                ["members"] = new JsonObject
                                {
                                    ["type"] = "array",
                                    ["items"] = new JsonObject
                                    {
                                        ["type"] = "object",
                                        ["properties"] = new JsonObject
                                        {
                                            ["name"] = Prop("string", "Field name, e.g. 'name'."),
                                            ["type"] = Prop("string", "IEC data type, e.g. 'BOOL', 'INT', 'DINT', 'REAL', 'STRING(20)', 'ARRAY[0..9] OF INT'."),
                                            ["comment"] = Prop("string", "Optional member comment.")
                                        },
                                        ["required"] = new JsonArray("name", "type")
                                    }
                                }
                            },
                            ["required"] = new JsonArray("name", "members")
                        }
                    }
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_upsert_global_vars",
                "upsert_global_vars",
                "Create or update global variables in `全局变量表` of an .xdp project. Supports power-loss retentive variables (`keep: true` -> `VAR_GLOBAL RETAIN`, automatically allocated into hardware `HD`/`HM` retentive memory by XDPPro), explicit register mapping (`mapAddress: 'HD100'` -> `AT &HD100`), arrays of structs (`ARRAY[0..9] OF BorrowRecord`), and FunctionBlock instances.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["replaceAll"] = Prop("boolean", "If true, replace all user global variables; if false (default), merge by variable name."),
                    ["stCode"] = Prop("string", "Optional raw IEC ST VAR_GLOBAL / VAR_GLOBAL RETAIN declaration block."),
                    ["variables"] = new JsonObject
                    {
                        ["type"] = "array",
                        ["description"] = "Structured list of global variables to add or update.",
                        ["items"] = new JsonObject
                        {
                            ["type"] = "object",
                            ["properties"] = new JsonObject
                            {
                                ["name"] = Prop("string", "Global variable identifier, e.g. 'g_BorrowTable'."),
                                ["type"] = Prop("string", "IEC type, e.g. 'INT', 'DINT', 'STRING(24)', 'ARRAY[0..9] OF BorrowRecord', or an FB type name."),
                                ["keep"] = Prop("boolean", "Power-loss retentive (RETAIN / Keep). Default false."),
                                ["constant"] = Prop("boolean", "CONSTANT flag. Default false."),
                                ["mapAddress"] = Prop("string", "Optional explicit Xinje register address, e.g. 'HD100', 'D0', 'HM0', 'M0'."),
                                ["initialValue"] = Prop("string", "Optional initial value literal."),
                                ["comment"] = Prop("string", "Optional variable comment.")
                            },
                            ["required"] = new JsonArray("name", "type")
                        }
                    }
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_upsert_c_pou",
                "upsert_c_pou",
                "Create or update an IEC C-language Function (`pouType='Function'`, entry `void <Name>(...)`) or FunctionBlock (`pouType='FunctionBlock'`, entry `void <Name>_BODY(<Name>* self)`), natively cross-compile it with XDPPro's ARM GCC toolchain, and save the .xdp project. Inside C code, `#define SysRegAddr_HD_D_HM_M` exposes `D[]`, `HD[]`, `M[]`, `HM[]`, `SD[]`, `SFD[]`, and all `VAR_GLOBAL` variables/structs are directly accessible by name (`_STRING_N` fields use `.STR`).",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["name"] = Prop("string", "POU name (valid C identifier), e.g. 'WarehouseStep' or 'WarehouseEngine'."),
                    ["pouType"] = Prop("string", "'Function' (0-arg `void Name()` callable directly in MAIN Ladder as `LD SM0 / Name`) or 'FunctionBlock' (`void Name_BODY(Name* self)`). Default 'FunctionBlock'."),
                    ["cCode"] = Prop("string", "Complete C source code for the POU (may include helper static/inline C functions above the entry function)."),
                    ["comment"] = Prop("string", "Optional POU description comment."),
                    ["allowSaveWithErrors"] = Prop("boolean", "Save .xdp even if C cross-compilation fails (default false)."),
                    ["parameters"] = new JsonObject
                    {
                        ["type"] = "array",
                        ["description"] = "Optional POU formal parameters (VAR_INPUT, VAR_OUTPUT, VAR_IN_OUT, VAR).",
                        ["items"] = new JsonObject
                        {
                            ["type"] = "object",
                            ["properties"] = new JsonObject
                            {
                                ["name"] = Prop("string", "Parameter name."),
                                ["type"] = Prop("string", "IEC type, e.g. 'INT', 'DINT', 'BOOL'."),
                                ["classify"] = Prop("string", "'VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', or 'VAR' (default 'VAR_INPUT')."),
                                ["comment"] = Prop("string", "Optional parameter comment.")
                            },
                            ["required"] = new JsonArray("name", "type")
                        }
                    }
                }, new[] { "projectPath", "name", "cCode" })
            ),
            new(
                "xdp_upsert_st_pou",
                "upsert_st_pou",
                "Create or update an IEC 61131-3 Structured Text (ST) Function (`pouType='Function'`) or FunctionBlock (`pouType='FunctionBlock'`), translate it via XDPPro's native STToC compiler, cross-compile the generated C code via ARM GCC, and save the .xdp project. Returns line/column ST diagnostics if syntax or type checking fails.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["name"] = Prop("string", "POU name (valid IEC identifier), e.g. 'CalcFlow' or 'FountainStageFB'."),
                    ["pouType"] = Prop("string", "'Function' or 'FunctionBlock' (default 'FunctionBlock')."),
                    ["stCode"] = Prop("string", "IEC 61131-3 Structured Text body statements (e.g. `IF enable THEN outVal := inVal * 2; END_IF;`)."),
                    ["comment"] = Prop("string", "Optional POU description comment."),
                    ["allowSaveWithErrors"] = Prop("boolean", "Save .xdp even if ST/ARM compilation fails (default false)."),
                    ["parameters"] = new JsonObject
                    {
                        ["type"] = "array",
                        ["description"] = "Optional POU formal parameters (VAR_INPUT, VAR_OUTPUT, VAR_IN_OUT, VAR).",
                        ["items"] = new JsonObject
                        {
                            ["type"] = "object",
                            ["properties"] = new JsonObject
                            {
                                ["name"] = Prop("string", "Parameter name."),
                                ["type"] = Prop("string", "IEC type, e.g. 'INT', 'DINT', 'BOOL', 'REAL'."),
                                ["classify"] = Prop("string", "'VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', or 'VAR' (default 'VAR_INPUT')."),
                                ["comment"] = Prop("string", "Optional parameter comment.")
                            },
                            ["required"] = new JsonArray("name", "type")
                        }
                    }
                }, new[] { "projectPath", "name", "stCode" })
            ),
            new(
                "xdp_delete_pou",
                "delete_pou",
                "Delete a user POU from a working copy. Reject missing names and potential direct references in PLC1 ladder, POUs, C blocks and global variables. Native save may rewrite unrelated archive entries.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["name"] = Prop("string", "Name of the user POU to remove.")
                }, new[] { "projectPath", "name" })
            ),
            new(
                "xdp_read_ladder_il",
                "read_ladder_il",
                "Read a Ladder program from an .xdp project as Xinje Instruction List (IL) text and graphical node coordinates. Default = MAIN (`梯形图`); pass `module` = LAD POU name (e.g. `Motor1`) or module index to read a LAD Function/FunctionBlock POU. `;`-prefixed lines in `ilCode` are the row comments (type-25). Indexed instruction metadata (;N) cannot be rebuilt by full IL writes.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["module"] = Prop("string", "Optional ladder module: 'MAIN' (default), index ('0','1',...), or LAD module caption/POU name (e.g. 'Motor1')."),
                    ["includeNodes"] = Prop("boolean", "Include graphical node coordinates (default true; set false for small output ~8 KB vs ~52 KB on a 600-node MAIN).")
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_write_ladder_il",
                "write_ladder_il",
                "Identical IL is a no-op. Rewrites with indexed metadata are blocked to avoid losing it. Write full Xinje Instruction List (IL) code into a graphical Ladder module (default MAIN `梯形图`; pass `module` for a LAD POU such as `Motor1`) of an .xdp project using XDPPro's native multi-branch IL-to-Ladder layout engine. Supports all 607 Xinje instructions and arbitrary parallel/series branch topologies (`LD`, `LDI`, `LDP`, `LDF`, `AND`, `ANI`, `OR`, `ORI`, `ORB`, `ANB`, `MPS`, `MRD`, `MPP`, `LD>=`, `LD<`, `TMR T0 K50 K100`, `CNT`, `MOV`, `OUT`, `SET`, `RST`, and C/ST POU calls). `;text` lines become type-25 row comments (round-trips `xdp_read_ladder_il` output; a literal ASCII comma becomes `^*^` as XDPPro requires; write comments only as standalone lines, not inline). A `;` comment directly before an `OR`/`ORI` line is rejected up-front (it breaks whole-module Ladder->IL). A full rewrite that drops existing row comments returns `rowCommentsDropped` + `rowCommentWarning`; for small edits prefer `xdp_patch_ladder_il`. Note: 2-operand `TMR T0 K50` is auto-normalized to `TMR T0 K50 K100` (100ms timebase; use `K10` for 10ms or `K1` for 1ms).",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["ilCode"] = Prop("string", "Multi-line Xinje IL instructions (supports `OR`, `ORB`, `ANB`, `MPS/MRD/MPP`, `TMR`, `MOV`, POU calls). Prepend `;` lines to attach row comments."),
                    ["module"] = Prop("string", "Optional ladder module: 'MAIN' (default), index ('0','1',...), or LAD module caption/POU name (e.g. 'Motor1').")
                }, new[] { "projectPath", "ilCode" })
            ),
            new(
                "xdp_document_ladder",
                "document_ladder",
                "Add or replace row comments before GROUP or STL labels without rebuilding the ladder. Optionally update POU comments. Validates native IL and compiles a new copy. Only supports single-PLC, un-hashed compressed XDP archives.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Existing source .xdp. Never overwritten."),
                    ["outputPath"] = Prop("string", "New .xdp path. Must not exist."),
                    ["modules"] = Prop("object", "Module (MAIN or caption) -> anchor -> comment. GROUP#1 means first GROUP, S10 means STL S10. Example: { MAIN: { S10: '待机', 'GROUP#1': '初始化' } }."),
                    ["pouComments"] = Prop("object", "Optional map of existing POU name to description.")
                }, new[] { "projectPath", "outputPath" })
            ),
            new(
                "xdp_set_comments",
                "set_comments",
                "Batch set device/register comments (e.g. D0, HD0, M0, HM0, X0, Y0) in an .xdp project.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["comments"] = new JsonObject
                    {
                        ["type"] = "object",
                        ["description"] = "Map of register name -> comment text, e.g. {\"D0\": \"命令字\", \"HD100\": \"借用记录数\"}."
                    }
                }, new[] { "projectPath", "comments" })
            ),
            new(
                "xdp_compile_project",
                "compile_project",
                "Open an .xdp project headlessly and execute full native verification & cross-compilation across all user STRUCTs, Global Variable Tables, C POUs (ARM GCC), ST POUs (STToC + ARM GCC) and EVERY Ladder module (MAIN + LAD Function/FunctionBlock POUs), returning zero-error confirmation or diagnostics. The result includes `ladderCheck` (first failing module, e.g. 'ErrLadderToIlTopology (Motor1)') and `ladderChecks` (per-module `{module,index,result,ok}`). Results from project-opening tools carry `workerMs`, `openMs` (first open only; later calls in the same worker/batch hit the session project cache and return `projectCacheHit: true`), and `saveMs` for writes.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file.")
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_get_project_record",
                "get_project_record",
                "Read the PLC1 `记录` tab content (日常工作记录 `comment` + 下载信息 `dComment` + CreateDate/XDPProVersion) and the project info fields from `prjinfo.xmd` (projectAutherName, projectVersion, projectDesc, projectSerial, plcProjectMesVersion).",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file.")
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_set_project_record",
                "set_project_record",
                "Write the PLC1 `记录` tab content (日常工作记录 `comment`, 下载信息 `dComment`; `appendComment`/`appendDComment` append to existing text) and project info fields in `prjinfo.xmd` (`projectAuthor`, `projectVersion`, `projectDesc`, `projectSerial`, `plcProjectMesVersion`), then save. The prjinfo meta is preserved across later MCP saves. Use this to write the SOP modification record (日期/修改人/程序版本号/修改内容).",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["comment"] = Prop("string", "Full text of 日常工作记录 (PLC1 记录 tab)."),
                    ["dComment"] = Prop("string", "Full text of 下载信息."),
                    ["appendComment"] = Prop("string", "Append text to 日常工作记录 (with newline)."),
                    ["appendDComment"] = Prop("string", "Append text to 下载信息 (with newline)."),
                    ["projectAuthor"] = Prop("string", "ProjectAutherName in prjinfo.xmd (修改人/创建人)."),
                    ["projectVersion"] = Prop("string", "ProjectVersion in prjinfo.xmd, e.g. '2.1.0'."),
                    ["projectDesc"] = Prop("string", "ProjectDesc in prjinfo.xmd."),
                    ["projectSerial"] = Prop("string", "ProjectSerial in prjinfo.xmd."),
                    ["plcProjectMesVersion"] = Prop("string", "PLCProjectMesVersion in prjinfo.xmd (integer string, e.g. '2').")
                }, new[] { "projectPath" })
            ),
            new(
                "xdp_upsert_lad_pou",
                "upsert_lad_pou",
                "Create (or reuse) a Ladder Function/FunctionBlock POU module and optionally write its Ladder IL. Adds an empty LadModuleInfo + POUInfo at archive level, reopens via the native engine pipeline, writes `ilCode` through the same IL->Ladder layout engine as MAIN, saves, and returns the readback IL. Edit later with xdp_write_ladder_il(module=name) or xdp_patch_ladder_il. Row comments are `;` lines; never place a comment directly before an OR/ORI branch line.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["name"] = Prop("string", "POU / ladder module name, e.g. 'Motor3' or 'Feeder'. Must not contain spaces or XML specials."),
                    ["pouType"] = Prop("string", "'Function' (default) or 'FunctionBlock'."),
                    ["ilCode"] = Prop("string", "Optional Ladder IL for the POU (same syntax as xdp_write_ladder_il). Omit to create an empty module to fill later."),
                    ["comment"] = Prop("string", "Optional POU description comment."),
                    ["overwrite"] = Prop("boolean", "When the POU already exists: true (default) = update it; false = fail instead of touching it.")
                }, new[] { "projectPath", "name" })
            ),
            new(
                "xdp_search_project",
                "search_project",
                "Search an .xdp project for a substring/regex across ALL ladder modules (instructions + row comments, with module and IL line number), ST/C POU source, device comments, and the PLC1 record tab. Fast way to answer 'where is M20 / YV3 / TMR T101 used?' without dumping the whole ladder.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["pattern"] = Prop("string", "Text to find; a .NET regex when regex=true."),
                    ["regex"] = Prop("boolean", "Treat pattern as a regular expression (default false = plain substring)."),
                    ["ignoreCase"] = Prop("boolean", "Case-insensitive search (default true)."),
                    ["projectCommentsOnly"] = Prop("boolean", "Search only saved PLC1 register comments, excluding vendor defaults."),
                    ["scope"] = Prop("string", "'all' (default), 'ladder', 'pou', 'comments', or 'record'."),
                    ["module"] = Prop("string", "Optional ladder module / POU name filter (e.g. 'Motor1')."),
                    ["maxResults"] = Prop("integer", "Cap on returned matches (default 200).")
                }, new[] { "projectPath", "pattern" })
            ),
            new(
                "xdp_patch_ladder_il",
                "patch_ladder_il",
                "Targeted find/replace edits on one ladder module's IL (e.g. retime TMR presets, rename X6->X16, change DRVI speeds) without rewriting the whole program. Supports plain or regex replacements, per-replacement hit limits, `dryRun` preview (changed lines only), auto row-comment guard, save and readback verification. Prefer this over xdp_write_ladder_il for small edits on large programs.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path to the .xdp project file."),
                    ["module"] = Prop("string", "Optional ladder module: 'MAIN' (default), index, or LAD POU name."),
                    ["replacements"] = new JsonObject
                    {
                        ["type"] = "array",
                        ["description"] = "List of {from, to, regex?, count?} replacements applied in order.",
                        ["items"] = new JsonObject
                        {
                            ["type"] = "object",
                            ["properties"] = new JsonObject
                            {
                                ["from"] = Prop("string", "Text (or regex) to find."),
                                ["to"] = Prop("string", "Replacement text."),
                                ["regex"] = Prop("boolean", "Treat 'from' as regex (default false)."),
                                ["count"] = Prop("integer", "Max replacements for this entry (0/omitted = all).")
                            },
                            ["required"] = new JsonArray("from", "to")
                        }
                    },
                    ["dryRun"] = Prop("boolean", "If true, only report the changed lines and do not save.")
                }, new[] { "projectPath", "replacements" })
            ),
            new(
                "xdp_build_project",
                "build_project",
                "Declarative one-shot builder: headlessly creates a Xinje .xdp project for `model`, defines `structs`, defines retentive/mapped `globalVars`, creates & natively compiles all `cPous` via ARM GCC, writes `mainLadderIl` into graphical MAIN Ladder, sets `comments`, saves the .xdp file, and performs a round-trip reopen verification.",
                Schema(new JsonObject
                {
                    ["projectPath"] = Prop("string", "Absolute path for the output .xdp project file."),
                    ["model"] = Prop("string", "Target Xinje PLC model, e.g. 'XDH-60T4' or 'XDH-60T4-E'."),
                    ["structs"] = new JsonObject { ["type"] = "array", ["description"] = "User STRUCT definitions (same format as xdp_upsert_structs)." },
                    ["structsStCode"] = Prop("string", "Optional raw IEC ST TYPE...END_TYPE block."),
                    ["globalVars"] = new JsonObject { ["type"] = "array", ["description"] = "Global variable definitions (same format as xdp_upsert_global_vars)." },
                    ["globalVarsStCode"] = Prop("string", "Optional raw IEC ST VAR_GLOBAL...END_VAR block."),
                    ["cPous"] = new JsonObject { ["type"] = "array", ["description"] = "List of C POUs (`{ name, pouType, parameters, cCode, comment }`)." },
                    ["stPous"] = new JsonObject { ["type"] = "array", ["description"] = "List of Structured Text (ST) POUs (`{ name, pouType, parameters, stCode, comment }`)." },
                    ["mainLadderIl"] = Prop("string", "Optional MAIN Ladder IL instructions (full multi-branch `OR`/`ORB`/`ANB`/`MPS`/`MPP`/`TMR` supported)."),
                    ["comments"] = new JsonObject { ["type"] = "object", ["description"] = "Optional map of register name -> comment." }
                }, new[] { "projectPath", "model" })
            )
        };
    }

    private static JsonObject Prop(string type, string description) => new()
    {
        ["type"] = type,
        ["description"] = description
    };

    private static JsonObject Schema(JsonObject properties, IEnumerable<string> required)
    {
        var reqArr = new JsonArray();
        foreach (string r in required) reqArr.Add(r);
        return new JsonObject
        {
            ["type"] = "object",
            ["properties"] = properties,
            ["required"] = reqArr
        };
    }
}
