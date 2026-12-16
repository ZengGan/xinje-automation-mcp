using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace XinjeXdp.Worker
{
    public sealed partial class XdpEngine
    {
        private static bool SameName(string a, string b) =>
            string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

        private static XElement ReadPart(ZipArchive zip, string part) =>
            XElement.Parse(ReadZipText(zip, "plc1/" + part + ".xmd"), LoadOptions.PreserveWhitespace);

        private static Dictionary<string, string> ReadProjectComments(string path)
        {
            var map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            using (var zip = ZipFile.OpenRead(path))
            {
                var root = ReadPart(zip, "regcomment");
                if (root.Element("RegComments")?.HasElements == true)
                    throw new InvalidDataException("Uncompressed register comments are not supported.");
                string data = (string)root.Element("CompressRegComments") ?? "";
                foreach (string line in data.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
                {
                    int sep = line.IndexOf(':');
                    if (sep < 1) throw new InvalidDataException("Invalid register comment row.");
                    map.Add(line.Substring(0, sep), line.Substring(sep + 1));
                }
            }
            return map;
        }

        private static bool HasPouOrModule(string path, string name)
        {
            using (var zip = ZipFile.OpenRead(path))
                return ReadPart(zip, "poulist").Descendants("POUInfo").Any(x => SameName((string)x.Element("Name"), name))
                    || ReadPart(zip, "ladmodules").Descendants("LadModuleInfo").Any(x => SameName((string)x.Element("Caption"), name));
        }

        // Conservative direct reference check. Do not treat a POU's own compiled body as an incoming call.
        private static string CheckPouRemoval(string path, string name)
        {
            using (var zip = ZipFile.OpenRead(path))
            {
                var list = ReadPart(zip, "poulist");
                var target = list.Descendants("POUInfo").SingleOrDefault(x => SameName((string)x.Element("Name"), name));
                if (target == null) return "User POU not found: " + name;
                target.Remove();
                var ladder = ReadPart(zip, "ladmodules");
                var modules = ladder.Descendants("LadModuleInfo").ToList();
                foreach (var mod in modules.Skip(1).Where(m => SameName((string)m.Element("Caption"), name)))
                    mod.Remove();
                var symbol = new Regex(@"(?<!\w)" + Regex.Escape(name) + @"(?!\w)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
                foreach (var root in new[] { list, ladder, ReadPart(zip, "globalvartablelist") })
                    if (root.DescendantNodes().OfType<XText>().Any(x => symbol.IsMatch(x.Value)))
                        return "Possible reference to " + name + " in " + root.Name + ". Inspect references first.";
                foreach (var entry in zip.Entries.Where(e => e.FullName.EndsWith(".fcb", StringComparison.OrdinalIgnoreCase)))
                    if (symbol.IsMatch(ReadZipText(zip, entry.FullName)))
                        return "Possible reference to " + name + " in " + entry.FullName;
            }
            return null;
        }

        private Dictionary<string, object> WriteExistingLadder(object plc, string il, string selector, Dictionary<string, object> before)
        {
            string old = (string)before["ilCode"];
            if (!(bool)before["ladderToIlValid"])
                return Err("Cannot safely rewrite a module without valid native IL.");
            if (il.Replace("\r\n", "\n").Trim() == old)
                return new Dictionary<string, object>
                {
                    ["ok"] = true, ["unchanged"] = true, ["module"] = selector ?? "MAIN",
                    ["moduleCaption"] = before["moduleCaption"], ["readbackIl"] = old,
                    ["commentRowCount"] = old.Split('\n').Count(s => s.StartsWith(";")),
                    ["instructionCount"] = old.Split('\n').Count(s => s.Length > 0 && !s.StartsWith(";")),
                    ["placedNodeCount"] = before["nodeCount"], ["placedNodes"] = before["nodes"]
                };
            // Native IL -> LAD silently drops ;N references into LadNodesInstExInfoArr.
            if (new[] { old, il }.Any(text => text.Split('\n').Any(s => !s.StartsWith(";") && Regex.IsMatch(s, @";\d+\s*$"))))
                return Err("Indexed ladder metadata would be lost. Use xdp_document_ladder for comments.");
            bool success = false;
            try
            {
                var result = WriteMainLadderInternal(plc, il, selector);
                success = (bool)result["ok"];
                return result;
            }
            finally
            {
                // The native layout code starts by clearing the in-memory grid.
                if (!success) InvalidateProjectCache();
            }
        }

        private static string CommentText(object value)
        {
            if (!(value is string s) || string.IsNullOrWhiteSpace(s) || s.IndexOfAny(new[] { '\r', '\n', '\t' }) >= 0
                || s.Contains("^*^") || s.Contains(";"))
                throw new InvalidDataException("Expected a single-line comment without semicolon, tab or ^*^.");
            return s.Trim();
        }

        private static SortedDictionary<int, string> ReadGridRows(XElement element)
        {
            var rows = new SortedDictionary<int, string>();
            foreach (var line in element.Value.Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                int colon = line.IndexOf(':');
                if (colon < 1 || !int.TryParse(line.Substring(0, colon), out int row) || row < 0)
                    throw new InvalidDataException("Invalid compressed row in " + element.Name);
                rows.Add(row, line.Substring(colon + 1));
            }
            return rows;
        }

        private static string PackGridRows(SortedDictionary<int, string> rows) =>
            string.Concat(rows.Select(pair => "\n" + pair.Key + ":" + pair.Value));

        // Only standalone labels are legal insertion points. Shift horizontal/vertical wiring
        // and nodes by the same number of rows. Never split a branch or regenerate an instruction.
        private static int AnnotateGrid(XElement grid, Dictionary<string, object> edits)
        {
            if (grid == null || grid.Element("CompressLadNodes") == null || grid.Element("CompressLines") == null ||
                !string.IsNullOrWhiteSpace((string)grid.Element("CompressExtendData")) ||
                new[] { "LadNodesArr", "LadNodesLineArr", "LadNodesExtendDataArr" }.Any(k => grid.Element(k)?.HasElements == true))
                throw new InvalidDataException("Unsupported ladder grid or extended row data.");
            var nodes = ReadGridRows(grid.Element("CompressLadNodes"));
            var lines = ReadGridRows(grid.Element("CompressLines"));
            var anchors = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            int group = 0;
            foreach (var row in nodes)
            {
                var match = Regex.Match(row.Value, @"^0,0,14,(GROUP|STL\s+(S\d+))(?:;\d+)?,\z");
                if (match.Success)
                    anchors.Add(match.Groups[2].Success ? match.Groups[2].Value : "GROUP#" + (++group), row.Key);
            }
            var inserts = new SortedDictionary<int, string>();
            foreach (var edit in edits)
            {
                if (!anchors.TryGetValue(edit.Key, out int row) || lines.ContainsKey(row))
                    throw new InvalidDataException("Missing or wired label: " + edit.Key);
                string comment = "0,0,25,;" + CommentText(edit.Value).Replace(",", "^*^") + ",";
                if (nodes.TryGetValue(row - 1, out string prev) && prev.StartsWith("0,0,25,;"))
                    nodes[row - 1] = comment;
                else
                    inserts.Add(row, comment);
            }
            int Shift(int row) => row + inserts.Keys.Count(k => k <= row);
            var shifted = new SortedDictionary<int, string>();
            foreach (var row in nodes) shifted.Add(Shift(row.Key), row.Value);
            foreach (var row in inserts) shifted.Add(Shift(row.Key) - 1, row.Value);
            grid.Element("CompressLadNodes").Value = PackGridRows(shifted);
            var wires = new SortedDictionary<int, string>();
            foreach (var line in lines) wires.Add(Shift(line.Key), line.Value);
            grid.Element("CompressLines").Value = PackGridRows(wires);
            var cursor = grid.Element("CurRowIndex");
            if (cursor != null) cursor.Value = Shift((int)cursor).ToString();
            return inserts.Count;
        }

        private Dictionary<string, string> NativeInstructions(object plc)
        {
            var result = new Dictionary<string, string>();
            foreach (var item in ListLadderModules(plc))
            {
                string key = (string)item["caption"];
                var read = ReadMainLadderInternal(plc, item["index"].ToString());
                if (!(bool)read["ladderToIlValid"]) throw new InvalidDataException("Invalid ladder: " + key);
                result.Add(key, string.Join("\n", ((string)read["ilCode"]).Split('\n').Where(s => !s.StartsWith(";"))));
            }
            if (result.Count == 0) throw new InvalidDataException("No ladder modules.");
            return result;
        }

        private static void StoreXml(Dictionary<string, byte[]> entries, string key, XElement root)
        {
            using (var ms = new MemoryStream())
            {
                root.Save(ms, SaveOptions.DisableFormatting);
                entries[key] = ms.ToArray();
            }
        }

        private Dictionary<string, object> HandleDocumentLadder(Dictionary<string, object> args)
        {
            string path = RequireExistingPath(args, "projectPath");
            string output = Path.GetFullPath(GetStr(args, "outputPath") ?? "");
            if (!SameName(Path.GetExtension(output), ".xdp") || File.Exists(output))
                return Err("Specify a new .xdp outputPath. Existing projects cannot be overwritten.");
            var modules = GetDict(args, "modules");
            var descriptions = GetDict(args, "pouComments");
            if (modules.Count + descriptions.Count == 0) return Err("Provide modules and/or pouComments.");
            string tmp = output + "." + Guid.NewGuid().ToString("N") + ".xdp";
            int inserted = 0, requested = 0;
            try
            {
                File.Copy(path, tmp);
                using (var zip = ZipFile.OpenRead(tmp))
                {
                    if (zip.Entries.Any(e => SameName(e.FullName, "prjhashs.xmd")) ||
                        (int?)XElement.Parse(ReadZipText(zip, "prjinfo.xmd")).Element("PLCCount") != 1)
                        return Err("Requires an un-hashed single-PLC project.");
                }
                var original = NativeInstructions(OpenProjectInternal(tmp, forceReload: true));
                InvalidateProjectCache();
                PatchZipXml(tmp, entries =>
                {
                    XElement Part(string key) => XElement.Load(new MemoryStream(entries[key]), LoadOptions.PreserveWhitespace);
                    const string lad = "plc1/ladmodules.xmd", main = "plc1/ladnodes_instlist.xmd", pou = "plc1/poulist.xmd";
                    var tree = Part(lad);
                    var all = tree.Descendants("LadModuleInfo").ToList();
                    if (all.Count != original.Count) throw new InvalidDataException("Unexpected module count.");
                    var seen = new HashSet<XElement>();
                    foreach (var module in modules)
                    {
                        var target = SameName(module.Key, "MAIN") ? all.First() :
                            all.SingleOrDefault(m => SameName((string)m.Element("Caption"), module.Key));
                        var edits = GetDict(modules, module.Key);
                        if (target == null || !seen.Add(target) || edits.Count == 0)
                            throw new InvalidDataException("Unknown, duplicate or empty module: " + module.Key);
                        var grid = target.Element("LadNodes");
                        if (grid == null || (bool?)target.Element("LadNodes_InstList") != true)
                            throw new InvalidDataException("Expected a graphical ladder module.");
                        if (target == all[0])
                        {
                            var mirror = Part(main);
                            var second = mirror.Element("LadNodes");
                            foreach (var field in new[] { "CompressLadNodes", "CompressLines" })
                                if ((string)grid.Element(field) != (string)second.Element(field))
                                    throw new InvalidDataException("MAIN grid and legacy copy disagree.");
                            AnnotateGrid(second, edits);
                            StoreXml(entries, main, mirror);
                        }
                        requested += edits.Count;
                        inserted += AnnotateGrid(grid, edits);
                    }
                    if (modules.Count > 0) StoreXml(entries, lad, tree);
                    if (descriptions.Count > 0)
                    {
                        var list = Part(pou);
                        foreach (var desc in descriptions)
                        {
                            var p = list.Descendants("POUInfo").SingleOrDefault(x => SameName((string)x.Element("Name"), desc.Key));
                            var info = p?.Element("ExtendInfo");
                            if (info == null) throw new InvalidDataException("Missing POU: " + desc.Key);
                            info.SetElementValue("Comment", CommentText(desc.Value));
                        }
                        StoreXml(entries, pou, list);
                    }
                    return true;
                });
                var plc = OpenProjectInternal(tmp, forceReload: true);
                var after = NativeInstructions(plc);
                if (original.Count != after.Count || original.Any(m => !after.TryGetValue(m.Key, out var il) || m.Value != il))
                    return Err("Native instruction comparison failed. Output discarded.");
                var compile = CompileAllOnPlc(plc, tmp);
                if (!(bool)compile["ok"])
                    return new Dictionary<string, object> { ["ok"] = false, ["stage"] = "compile", ["compile"] = compile };
                File.Move(tmp, output);
                return new Dictionary<string, object>
                {
                    ["ok"] = true, ["outputPath"] = output, ["inserted"] = inserted, ["updated"] = requested - inserted,
                    ["pouComments"] = descriptions.Count, ["verifiedModules"] = original.Count,
                    ["ladderChecks"] = compile["ladderChecks"], ["pouCompileCount"] = compile["pouCompileCount"]
                };
            }
            finally
            {
                InvalidateProjectCache();
                if (File.Exists(tmp)) File.Delete(tmp);
                if (File.Exists(tmp + ".xmlpatch.tmp")) File.Delete(tmp + ".xmlpatch.tmp");
            }
        }
    }
}
