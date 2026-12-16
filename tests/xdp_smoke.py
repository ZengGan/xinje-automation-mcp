# -*- coding: utf-8 -*-
"""Read-mostly smoke test of xinje-xdppro-mcp against an EXISTING project (copy-based, safe).

Checks:
  - project opens; inspect lean returns modules/POU/record; compile on a COPY passes;
  - every ladder module reads back as valid IL;
  - MAIN IL roundtrip (write back the read IL) preserves row comments and compiles;
  - search works; record reads.
Never writes to the given project; all writes happen on a temp copy.

Usage:
  python tests/xdp_smoke.py --project "<path-to.xdp>" [--exe <exe>] [--keep]
"""
import argparse, hashlib, json, pathlib, shutil, subprocess, sys, tempfile

from xdp_session import McpSession

ROOT = pathlib.Path(__file__).resolve().parent
DEFAULT_EXE = ROOT.parent / 'src' / 'XinjeXdp.McpServer' / 'bin' / 'Release' / 'net8.0' / 'xinje-xdppro-mcp.exe'
PASS, FAIL, SKIP = [], [], []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(detail)[:400]) if (detail and not cond) else ''), flush=True)


def skip(name, why):
    SKIP.append(name)
    print('SKIP ' + name + ' :: ' + why, flush=True)


def batch(exe, calls, timeout=300):
    if isinstance(exe, McpSession):
        return exe.batch(calls, timeout)
    d = pathlib.Path(tempfile.mkdtemp(prefix='xdpsmoke_'))
    f = d / 'calls.json'
    f.write_text(json.dumps(calls, ensure_ascii=False), encoding='utf-8')
    out = pathlib.Path(str(f) + '.out')
    subprocess.run([str(exe), 'cli', 'batch', '@' + str(f), '--quiet', '--json-out', str(out)], capture_output=True, timeout=timeout)
    rows = json.loads(out.read_text(encoding='utf-8')) if out.exists() else {'results': []}
    shutil.rmtree(d, ignore_errors=True)
    return rows


def get(rows, tool, idx=0):
    hits = [r for r in rows.get('results', []) if r.get('tool') == tool]
    return (hits[idx].get('result') or {}, hits[idx].get('ok')) if idx < len(hits) else ({}, False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', required=True)
    ap.add_argument('--exe', default=str(DEFAULT_EXE))
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--cli-batch', action='store_true', help='Restart the worker for each CLI batch')
    a = ap.parse_args()
    src = pathlib.Path(a.project).resolve()
    exe = pathlib.Path(a.exe).resolve()
    if not src.exists():
        print('project not found:', src)
        return 2
    if a.cli_batch:
        return run_checks(a, exe)
    with McpSession(exe) as session:
        return run_checks(a, session)


def run_checks(a, exe):
    src = pathlib.Path(a.project).resolve()
    md5 = hashlib.md5(src.read_bytes()).hexdigest()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='xdpsmoke_work_'))
    W = tmp / src.name
    shutil.copyfile(src, W)
    P = str(W)

    rows = batch(exe, [
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
        {'tool': 'xdp_get_project_record', 'args': {'projectPath': P}},
    ])
    ins, iok = get(rows, 'xdp_inspect_project')
    comp, cok = get(rows, 'xdp_compile_project')
    rec, rok = get(rows, 'xdp_get_project_record')
    mods = [m.get('caption') for m in ins.get('ladModules', [])]
    check('S1 project opens + inspect', iok and ins.get('ok') is True and len(mods) >= 1, ins.get('error'))
    check('S2 compile on copy', cok and comp.get('ok') is True and comp.get('ladderCheck') == 'OK' and all(x.get('ok') for x in comp.get('ladderChecks', [])),
          {'ok': comp.get('ok'), 'ladder': comp.get('ladderCheck'), 'checks': comp.get('ladderChecks')})
    check('S3 record/info readable', rok and 'record' in rec and 'projectInfo' in rec, list(rec.keys()))

    # read every module
    calls = []
    for m in mods:
        args = {'projectPath': P, 'includeNodes': False}
        if m and m != '梯形图':
            args['module'] = m
        calls.append({'tool': 'xdp_read_ladder_il', 'args': args})
    rows = batch(exe, calls)
    ils = []
    for i, m in enumerate(mods):
        il, _ = get(rows, 'xdp_read_ladder_il', i)
        ils.append(il)
        check(f'S4 read module {m!r}', il.get('ladderToIlValid') is True and isinstance(il.get('ilCode'), str) and il.get('moduleCaption') == m,
              {'valid': il.get('ladderToIlValid'), 'nodes': il.get('nodeCount'), 'cap': il.get('moduleCaption')})
    main_il = (ils[0].get('ilCode') or '') if ils else ''
    ncmt = sum(1 for l in main_il.splitlines() if l.startswith(';'))

    rows = batch(exe, [
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'ilCode': main_il}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'includeNodes': False}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    w, _ = get(rows, 'xdp_write_ladder_il')
    rb, _ = get(rows, 'xdp_read_ladder_il')
    c2, _ = get(rows, 'xdp_compile_project')
    check('S5 identical IL skips save', w.get('ok') and w.get('unchanged') and hashlib.md5(W.read_bytes()).hexdigest() == md5, w.get('error'))
    check('S5 MAIN IL roundtrip identical', rb.get('ilCode') == main_il and rb.get('ladderToIlValid') is True, {'same': rb.get('ilCode') == main_il, 'valid': rb.get('ladderToIlValid')})
    check('S6 row comments preserved on rewrite', (w.get('rowCommentsDropped') or 0) == 0 and (w.get('commentRowCount') or 0) == ncmt,
          {'before': w.get('rowCommentsBefore'), 'after': w.get('commentRowCount'), 'dropped': w.get('rowCommentsDropped'), 'expected': ncmt, 'errs': w.get('errors')})
    check('S7 compile after roundtrip', c2.get('ok') is True and c2.get('ladderCheck') == 'OK', {'ladder': c2.get('ladderCheck'), 'checks': c2.get('ladderChecks')})

    rows = batch(exe, [{'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': 'X0'}}])
    s, _ = get(rows, 'xdp_search_project')
    check('S8 search returns matches', s.get('ok') is True and s.get('matchCount', 0) > 0, s.get('error') or s.get('matchCount'))
    check('S9 original project untouched', hashlib.md5(src.read_bytes()).hexdigest() == md5)

    print(f'\n==== {len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped ====')
    if FAIL:
        print('FAILED:', FAIL)
    if not a.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())
