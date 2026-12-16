# -*- coding: utf-8 -*-
"""Self-contained regression suite for xinje-xdppro-mcp (no external project required).

Builds its own fixture .xdp in a temp folder (create_project + build_project + upsert_lad_pou),
then exercises every tool group: read/write ladder IL, row-comment guard/warnings, patch,
search, upsert/delete LAD POU, compile ladderChecks (incl. a broken-module negative test),
record/prjinfo persistence, inspect lean/full, session project cache, empty-IL clear.

Usage:
  python tests/xdp_regression.py [--exe <xinje-xdppro-mcp.exe>] [--keep]
Exit code 0 = all checks passed.

Notes:
- Uses one worker by default. Pass --cli-batch to force independent cold starts.
- Never modifies any existing project; everything happens in a temp dir.
"""
import argparse, hashlib, json, pathlib, re, shutil, subprocess, sys, tempfile, zipfile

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
    d = pathlib.Path(tempfile.mkdtemp(prefix='xdpreg_'))
    f = d / 'calls.json'
    f.write_text(json.dumps(calls, ensure_ascii=False), encoding='utf-8')
    out = pathlib.Path(str(f) + '.out')
    p = subprocess.run([str(exe), 'cli', 'batch', '@' + str(f), '--quiet', '--json-out', str(out)],
                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if not out.exists():
        shutil.rmtree(d, ignore_errors=True)
        return {'ok': False, 'results': [], 'stderr': p.stderr, 'rc': p.returncode}
    rows = json.loads(out.read_text(encoding='utf-8'))
    shutil.rmtree(d, ignore_errors=True)
    return rows


def get(rows, tool, idx=0):
    hits = [r for r in rows.get('results', []) if r.get('tool') == tool]
    if idx >= len(hits):
        return {}, False
    return (hits[idx].get('result') or {}), hits[idx].get('ok')


MAIN_IL = """;初始化
GROUP
LD SM0
TMR T5 K30 K100
;启动自锁
LD X0
OR M10
ANI X1
OUT M10
;输出
LD M10
OUT Y0
;延时 T10 0.5s
LD M10
TMR T10 K5 K100
;完成
LD T10
OUT M11
GROUPE"""
POU_IL = """;Motor1 回零
GROUP
LDP M15
STOP Y0 K1
;回零运行
LD M15
AND X3
AND X27
DRVI K-99999999 HD1026 HD1022 Y0 Y2
;到位
LDP X27
STOP Y0 K0
GROUPE"""
COMMENTS = {'X0': '启动按钮', 'X1': '停止按钮', 'M10': '运行中', 'Y0': '电机脉冲', 'T10': '延时 T10', 'M15': '复位中'}


def build_fixture(exe, tmpdir):
    W = tmpdir / 'fixture.xdp'
    P = str(W)
    rows = batch(exe, [{'tool': 'xdp_create_project', 'args': {'projectPath': P, 'model': 'XD5-60T6'}}])
    c, ok = get(rows, 'xdp_create_project')
    check('F create_project', ok and c.get('ok') is True and W.exists(), c)
    rows = batch(exe, [{'tool': 'xdp_build_project', 'args': {
        'projectPath': P, 'model': 'XD5-60T6',
        'variables': [{'name': 'RunOK', 'type': 'BOOL'}],
        'comments': COMMENTS,
        'mainLadderIl': MAIN_IL}}])
    b, ok = get(rows, 'xdp_build_project')
    rt = b.get('roundTripInspection') or {}
    check('F build_project', ok and b.get('ok') is True and (rt.get('mainLadder') or {}).get('ilCode') == MAIN_IL, b.get('stage') or b.get('compileAudit'))
    rows = batch(exe, [{'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': 'Motor1', 'ilCode': POU_IL, 'comment': '轴1 回零 POU'}}])
    u, ok = get(rows, 'xdp_upsert_lad_pou')
    check('F upsert_lad_pou', ok and u.get('ok') is True and u.get('ladderToIlValid') is True and u.get('nodeCount', 0) > 0, u.get('error') or u.get('create'))
    return W


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', default=str(DEFAULT_EXE))
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--cli-batch', action='store_true', help='Restart the worker for each CLI batch')
    a = ap.parse_args()
    exe = pathlib.Path(a.exe).resolve()
    if not exe.exists():
        print('exe not found:', exe)
        return 2
    if a.cli_batch:
        return run_checks(a, exe)
    with McpSession(exe) as session:
        return run_checks(a, session)


def run_checks(a, exe):
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix='xdpreg_fixture_'))
    W = build_fixture(exe, tmpdir)
    P = str(W)

    # ---------- R1/R7/R9/R10: read + inspect + compile ----------
    rows = batch(exe, [
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'includeNodes': False}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'module': 'Motor1', 'includeNodes': False}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    ins, _ = get(rows, 'xdp_inspect_project')
    main, _ = get(rows, 'xdp_read_ladder_il', 0)
    pou, _ = get(rows, 'xdp_read_ladder_il', 1)
    comp, _ = get(rows, 'xdp_compile_project')
    check('R1 read MAIN IL', main.get('ladderToIlValid') is True and main.get('ilCode') == MAIN_IL and 'nodes' not in main,
          {'v': main.get('ladderToIlValid'), 'bytes': len(json.dumps(main)), 'il': (main.get('ilCode') or '')[:120]})
    check('R1 read LAD POU', pou.get('ladderToIlValid') is True and pou.get('ilCode') == POU_IL and pou.get('moduleCaption') == 'Motor1',
          {'v': pou.get('ladderToIlValid'), 'cap': pou.get('moduleCaption'), 'il': (pou.get('ilCode') or '')[:120]})
    check('R1 row comments in IL', sum(1 for l in main['ilCode'].splitlines() if l.startswith(';')) == 5, main.get('ilCode'))
    check('R9 inspect lean default', 'registerComments' not in ins and 'registerCommentSample' in ins
          and (ins.get('mainLadder') or {}).get('nodesOmitted') is True and ins.get('registerCommentCount', 0) >= 6,
          {'keys': list(ins.keys()), 'rc': ins.get('registerCommentCount')})
    check('R9 inspect ladModules', [(m.get('caption'), m.get('rowCount'), m.get('commentRowCount')) for m in ins.get('ladModules', [])]
          == [('梯形图', 13, 5), ('Motor1', 8, 3)], ins.get('ladModules'))
    check('R9 inspect record/projectInfo', 'record' in ins and 'projectInfo' in ins, list(ins.keys()))
    check('R10 cache hit after first call', main.get('projectCacheHit') is True and 'workerMs' in main, {'hit': main.get('projectCacheHit')})
    check('R7 compile ok (2 modules)', rows.get('ok') and comp.get('ok') is True and comp.get('ladderCheck') == 'OK'
          and [(x['module'], x['result'], x['ok']) for x in comp.get('ladderChecks', [])] == [('梯形图', 'OK', True), ('Motor1', 'OK', True)],
          comp.get('ladderChecks'))

    # ---------- R9b: full inspect flags ----------
    rows = batch(exe, [
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P, 'includeRegisterComments': True, 'includeLadderNodes': True}},
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P, 'includeLadder': False}},
    ])
    full, _ = get(rows, 'xdp_inspect_project', 0)
    nolad, _ = get(rows, 'xdp_inspect_project', 1)
    check('R9 full inspect flags', 'registerComments' in full and 'nodes' in (full.get('mainLadder') or {}) and 'mainLadder' not in nolad,
          {'fullKeys': list(full.keys()), 'noLad': list(nolad.keys())})

    original_bytes = W.read_bytes()
    rows = batch(exe, [
        {'tool': 'xdp_delete_pou', 'args': {'projectPath': P, 'name': 'MissingPou'}},
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P, 'projectCommentsOnly': True, 'includeRegisterComments': True}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'scope': 'comments', 'pattern': 'SM0', 'projectCommentsOnly': True}},
    ])
    missing, _ = get(rows, 'xdp_delete_pou')
    saved, _ = get(rows, 'xdp_inspect_project')
    search, _ = get(rows, 'xdp_search_project')
    check('R12 missing POU rejected without save', missing.get('ok') is False and W.read_bytes() == original_bytes, missing)
    check('R12 saved comments only', saved.get('registerComments') == COMMENTS, saved.get('registerCommentCount'))
    check('R12 search excludes defaults', search.get('matchCount') == 0, search.get('error'))

    # ---------- R1b: MAIN roundtrip ----------
    il = main['ilCode']
    rows = batch(exe, [
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'ilCode': il}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'includeNodes': False}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    w, _ = get(rows, 'xdp_write_ladder_il')
    rb, _ = get(rows, 'xdp_read_ladder_il')
    c2, _ = get(rows, 'xdp_compile_project')
    check('R12 unchanged IL skips save', w.get('unchanged') and W.read_bytes() == original_bytes)
    check('R1 MAIN roundtrip identical', rb.get('ilCode') == il and rb.get('ladderToIlValid') is True, {'same': rb.get('ilCode') == il, 'valid': rb.get('ladderToIlValid')})
    check('R1 roundtrip keeps row comments', w.get('commentRowCount') == 5 and not w.get('rowCommentsDropped'),
          {'after': w.get('commentRowCount'), 'dropped': w.get('rowCommentsDropped'), 'errors': w.get('errors')})
    check('R7 compile after roundtrip', rows.get('ok') and c2.get('ladderCheck') == 'OK', c2.get('ladderCheck'))

    # ---------- R2: guard ----------
    rows = batch(exe, [{'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'ilCode': 'LD X0\nOR M10\n;bad\nOR M11\nOUT M12'}}])
    g, gok = get(rows, 'xdp_write_ladder_il')
    check('R2 comment-before-OR rejected', gok is False and any('must not sit' in e for e in (g.get('errors') or [])), g.get('errors'))
    rows = batch(exe, [{'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'includeNodes': False}}])
    m2, _ = get(rows, 'xdp_read_ladder_il')
    check('R2 rejected write left project unchanged', m2.get('ilCode') == il, 'changed' if m2.get('ilCode') != il else '')

    # ---------- R3: drop warning + restore ----------
    il_nocmt = '\n'.join(l for l in il.splitlines() if not l.startswith(';'))
    rows = batch(exe, [
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'ilCode': il_nocmt}},
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'ilCode': il}},
    ])
    w1, _ = get(rows, 'xdp_write_ladder_il', 0)
    w2, _ = get(rows, 'xdp_write_ladder_il', 1)
    check('R3 dropped comments warned', w1.get('rowCommentsDropped') == 5 and w1.get('rowCommentsBefore') == 5 and w1.get('rowCommentsAfter') == 0 and 'rowCommentWarning' in w1,
          {k: w1.get(k) for k in ('rowCommentsBefore', 'rowCommentsAfter', 'rowCommentsDropped')})
    check('R3 rewrite restores comments', w2.get('rowCommentsAfter') == 5 and not w2.get('rowCommentsDropped'), w2.get('rowCommentsAfter'))

    # ---------- R4: patch ----------
    rows = batch(exe, [{'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'dryRun': True, 'replacements': [{'from': 'TMR T10 K5 K100', 'to': 'TMR T10 K8 K100'}]}}])
    d0, _ = get(rows, 'xdp_patch_ladder_il')
    check('R4 dryRun reports line w/o writing', d0.get('ok') is True and d0.get('changedLineCount') == 1
          and d0.get('changedLines')[0] == {'line': 15, 'before': 'TMR T10 K5 K100', 'after': 'TMR T10 K8 K100'}, d0.get('changedLines'))
    rows = batch(exe, [
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'replacements': [{'from': 'TMR T10 K5 K100', 'to': 'TMR T10 K8 K100'}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'dryRun': True, 'replacements': [{'from': 'TMR T10 K8 K100', 'to': 'TMR T10 K5 K100'}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'replacements': [{'from': 'LD M10', 'to': 'LD M11', 'count': 1}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'dryRun': True, 'replacements': [{'from': 'TMR T10 K8 K100', 'to': 'TMR T10 K5 K100'}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'replacements': [{'from': 'ZZZ_NO_SUCH', 'to': 'X'}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'dryRun': True, 'replacements': [{'from': r'TMR T10 K(\d+) K100', 'to': r'TMR T10 K$1 K100', 'regex': True}]}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'module': 'Motor1', 'dryRun': True, 'replacements': [{'from': 'STOP Y0 K0', 'to': 'STOP Y0 K1'}]}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    pa, _ = get(rows, 'xdp_patch_ladder_il', 0)
    pdry, _ = get(rows, 'xdp_patch_ladder_il', 1)
    pc, _ = get(rows, 'xdp_patch_ladder_il', 2)
    pn, _ = get(rows, 'xdp_patch_ladder_il', 4)
    pr, _ = get(rows, 'xdp_patch_ladder_il', 5)
    pm_, _ = get(rows, 'xdp_patch_ladder_il', 6)
    c3, _ = get(rows, 'xdp_compile_project')
    check('R4 apply patch saves+validates', pa.get('ok') is True and pa.get('changedLineCount') == 1 and pa.get('ladderToIlValid') is True,
          {'ok': pa.get('ok'), 'valid': pa.get('ladderToIlValid'), 'err': pa.get('errors'), 'changed': pa.get('changedLineCount')})
    check('R4 dryRun sees applied change', pdry.get('changedLineCount') == 1 and pdry.get('changedLines')[0]['before'] == 'TMR T10 K8 K100', pdry.get('changedLines'))
    check('R4 count limit honoured (2 matches, 1 replaced)', pc.get('ok') is True and [x['hits'] for x in pc.get('replacements', [])] == [1] and pc.get('changedLineCount') == 1,
          {'r': pc.get('replacements'), 'c': pc.get('changedLineCount')})
    check('R4 no-match message, nothing written', pn.get('ok') is True and pn.get('changedLineCount') == 0 and 'message' in pn, pn.get('message'))
    check('R4 regex dryRun', pr.get('ok') is True and [x['hits'] for x in pr.get('replacements', [])] == [1], pr.get('replacements'))
    check('R4 patch POU module', pm_.get('ok') is True and pm_.get('changedLineCount') == 1 and pm_.get('moduleCaption') == 'Motor1', pm_.get('changedLines'))
    check('R7 compile after patches', c3.get('ladderCheck') == 'OK', {'ok': c3.get('ok'), 'ladder': c3.get('ladderCheck'), 'checks': c3.get('ladderChecks')})

    rows = batch(exe, [
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'replacements': [{'from': 'TMR T10 K8 K100', 'to': 'TMR T10 K5 K100'}, {'from': 'LD M11', 'to': 'LD M10', 'count': 1}]}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    pback, _ = get(rows, 'xdp_patch_ladder_il')
    cback, _ = get(rows, 'xdp_compile_project')
    check('R4 multi-replacement patch back + compile', pback.get('ok') is True and pback.get('changedLineCount') == 2 and cback.get('ladderCheck') == 'OK',
          {'changed': pback.get('changedLineCount'), 'ladder': cback.get('ladderCheck'), 'err': pback.get('errors')})

    # ---------- R5: search ----------
    rows = batch(exe, [
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': 'T10'}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': 'M10', 'maxResults': 2}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': '创建日期', 'scope': 'record'}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': '启动', 'scope': 'comments'}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': '回零', 'scope': 'ladder', 'module': 'Motor1'}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': '([', 'regex': True}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': 'x', 'scope': 'bogus'}},
        {'tool': 'xdp_search_project', 'args': {'projectPath': P, 'pattern': 't10', 'ignoreCase': False}},
    ])
    s0, _ = get(rows, 'xdp_search_project', 0)
    s1, _ = get(rows, 'xdp_search_project', 1)
    s2, _ = get(rows, 'xdp_search_project', 2)
    s3, _ = get(rows, 'xdp_search_project', 3)
    s4, _ = get(rows, 'xdp_search_project', 4)
    s5, _ = get(rows, 'xdp_search_project', 5)
    s6, _ = get(rows, 'xdp_search_project', 6)
    s7, _ = get(rows, 'xdp_search_project', 7)
    check('R5 search all scopes', set(s0.get('byKind', {})) >= {'instruction', 'rowComment', 'registerComment'}, s0.get('byKind'))
    check('R5 search maxResults/truncated', s1.get('matchCount') == 2 and s1.get('truncated') is True, {'c': s1.get('matchCount'), 't': s1.get('truncated')})
    check('R5 search record scope', s2.get('matchCount', 0) > 0 and set(s2.get('byKind', {})) == {'recordComment'}, s2.get('byKind'))
    check('R5 search comments scope', s3.get('matchCount', 0) > 0 and set(s3.get('byKind', {})) == {'registerComment'}, s3.get('byKind'))
    check('R5 search module filter', s4.get('matchCount', 0) > 0 and all(m.get('module') == 'Motor1' for m in s4.get('matches', [])), s4.get('matches'))
    check('R5 invalid regex friendly error', s5.get('ok') is False and 'Invalid regex' in (s5.get('error') or ''), s5.get('error'))
    check('R5 invalid scope friendly error', s6.get('ok') is False and 'Invalid scope' in (s6.get('error') or ''), s6.get('error'))
    check('R5 ignoreCase=false', s7.get('matchCount') == 0, s7.get('matchCount'))

    # ---------- R6: upsert LAD POU lifecycle ----------
    rows = batch(exe, [
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': 'RegPOU', 'comment': '回归测试 POU'}},
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P, 'module': 'RegPOU', 'ilCode': ';RegPOU\nLD SM0\nOUT M960\n;next\nLD M960\nOUT M961'}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': 'RegPOU', 'overwrite': False, 'ilCode': 'LD SM0\nOUT M962'}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'module': 'RegPOU', 'includeNodes': False}},
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': 'RegPOU', 'pouType': 'FunctionBlock', 'ilCode': 'LD SM0\nOUT M963'}},
        {'tool': 'xdp_delete_pou', 'args': {'projectPath': P, 'name': 'RegPOU'}},
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': '1bad'}},
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': 'Bad Name'}},
        {'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': P, 'name': '梯形图'}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
    ])
    u0, _ = get(rows, 'xdp_upsert_lad_pou', 0)
    wl, _ = get(rows, 'xdp_write_ladder_il')
    c4, _ = get(rows, 'xdp_compile_project', 0)
    u1, _ = get(rows, 'xdp_upsert_lad_pou', 1)
    rr, _ = get(rows, 'xdp_read_ladder_il')
    u2, _ = get(rows, 'xdp_upsert_lad_pou', 2)
    dl, _ = get(rows, 'xdp_delete_pou')
    ub, _ = get(rows, 'xdp_upsert_lad_pou', 3)
    un, _ = get(rows, 'xdp_upsert_lad_pou', 4)
    uc, _ = get(rows, 'xdp_upsert_lad_pou', 5)
    c5, _ = get(rows, 'xdp_compile_project', 1)
    check('R6 create empty LAD POU', u0.get('ok') is True and u0.get('existed') is False and (u0.get('create') or {}).get('moduleAdded') is True and u0.get('ladderToIlValid') is True, u0)
    check('R6 fill POU via write_ladder_il', wl.get('ok') is True and wl.get('commentRowCount') == 2, wl.get('errors'))
    check('R6 compile sees new POU', c4.get('ok') is True and any(p['name'] == 'RegPOU' and p['compileSuccess'] for p in c4.get('pouResults', [])), c4.get('pouResults'))
    check('R6 overwrite=false clean error', u1.get('ok') is False and 'already exists' in (u1.get('error') or ''), u1.get('error'))
    check('R6 failed overwrite left IL intact', 'M961' in (rr.get('ilCode') or '') and rr.get('ladderToIlValid') is True, rr.get('ilCode'))
    check('R6 update existing type->FunctionBlock', u2.get('ok') is True and u2.get('existed') is True and u2.get('pouType') == 'FunctionBlock',
          {'existed': u2.get('existed'), 'type': u2.get('pouType'), 'err': u2.get('error')})
    check('R6 delete LAD POU removes module', dl.get('ok') is True and dl.get('deletedPou') == 'RegPOU', dl)
    check('R6 invalid names rejected', ub.get('ok') is False and un.get('ok') is False and uc.get('ok') is False,
          {'digit': ub.get('error'), 'space': un.get('error'), 'main': uc.get('error')})
    check('R6 no stale LAD in same session', c5.get('ladderChecks') and not any(
        x['module'] == 'RegPOU' for x in c5['ladderChecks']), c5.get('ladderChecks'))
    check('R7 compile after delete OK', c5.get('ok') is True and c5.get('ladderCheck') == 'OK' and not any(p['name'] == 'RegPOU' for p in c5.get('pouResults', [])), c5.get('ladderChecks'))

    # ---------- R8: record + prjinfo persistence ----------
    rows = batch(exe, [
        {'tool': 'xdp_set_project_record', 'args': {'projectPath': P, 'appendComment': '--- 回归追加行 V9.9.9 ---', 'appendDComment': '回归下载提示', 'projectVersion': '9.9.9', 'projectAuthor': 'RegTest'}},
        {'tool': 'xdp_get_project_record', 'args': {'projectPath': P}},
        {'tool': 'xdp_set_comments', 'args': {'projectPath': P, 'comments': {'M9997': '回归注释'}}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P}},
        {'tool': 'xdp_get_project_record', 'args': {'projectPath': P}},
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': P}},
    ])
    g0, _ = get(rows, 'xdp_get_project_record', 0)
    g1, _ = get(rows, 'xdp_get_project_record', 1)
    ins1, _ = get(rows, 'xdp_inspect_project')
    check('R8 record append persisted', g0['record']['comment'].rstrip().endswith('--- 回归追加行 V9.9.9 ---') and g0['record']['dComment'].rstrip().endswith('回归下载提示'), g0['record']['comment'][-40:])
    check('R8 prjinfo written', g0['projectInfo']['projectVersion'] == '9.9.9' and g0['projectInfo']['projectAutherName'] == 'RegTest', g0['projectInfo'])
    check('R8 prjinfo survives later saves', g1['projectInfo']['projectVersion'] == '9.9.9' and g1['projectInfo']['projectAutherName'] == 'RegTest', g1['projectInfo'])
    check('R8 inspect exposes record/projectInfo', ins1.get('record', {}).get('comment', '').rstrip().endswith('--- 回归追加行 V9.9.9 ---') and ins1.get('projectInfo', {}).get('projectVersion') == '9.9.9', ins1.get('projectInfo'))
    check('R8 set_comments applied', ins1.get('registerCommentCount', 0) >= 7, ins1.get('registerCommentCount'))

    # ---------- R12: unknown module handling + numeric selector ----------
    rows = batch(exe, [
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'module': 'NoSuchPOU'}},
        {'tool': 'xdp_patch_ladder_il', 'args': {'projectPath': P, 'module': 'NoSuchPOU', 'replacements': [{'from': 'LD', 'to': 'LD'}]}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P, 'module': '1', 'includeNodes': False}},
    ])
    x0, _ = get(rows, 'xdp_read_ladder_il', 0)
    x1, _ = get(rows, 'xdp_patch_ladder_il', 0)
    x2, _ = get(rows, 'xdp_read_ladder_il', 1)
    check('R12 unknown module read -> error + availableModules', x0.get('error') and len(x0.get('availableModules', [])) == 2, x0.get('error'))
    check('R12 unknown module patch -> error + availableModules', x1.get('error') and len(x1.get('availableModules', [])) == 2, x1.get('error'))
    check('R12 numeric module selector', x2.get('ladderToIlValid') is True and x2.get('moduleCaption') == 'Motor1', x2.get('moduleCaption'))

    # Isolate deliberate corruption and destructive clear checks from the long-lived
    # fixture session. Some XDPPro builds retain project registrations after creation.
    if isinstance(exe, McpSession):
        with McpSession(exe.exe) as fresh:
            return check_copies(fresh, W, tmpdir, a)
    return check_copies(exe, W, tmpdir, a)


def check_copies(exe, W, tmpdir, a):
    # ---------- R7 negative: build a project whose POU has a comment before an OR row (fixture POU has no OR row) ----------
    # Use a second fixture-level POU to make a genuine OR branch, then break it.
    Wbrk = tmpdir / 'broken.xdp'
    shutil.copyfile(W, Wbrk)
    rows = batch(exe, [{'tool': 'xdp_upsert_lad_pou', 'args': {'projectPath': str(Wbrk), 'name': 'BreakPOU', 'ilCode': 'LD X0\nOR M10\nOUT M960'}}])
    u, ok = get(rows, 'xdp_upsert_lad_pou')
    if not ok:
        check('R7 broken module detected by name', False, u.get('error'))
    else:
        z = zipfile.ZipFile(Wbrk)
        data = {n: z.read(n) for n in z.namelist()}
        z.close()
        lm = data['plc1/ladmodules.xmd'].decode('utf-8-sig')
        m = re.search(r'<LadModuleInfo>(?:(?!</LadModuleInfo>).)*?<Caption>BreakPOU</Caption>.*?</LadModuleInfo>', lm, re.S)
        if not m:
            skip('R7 broken module detected by name', 'BreakPOU module block not found')
        else:
            mb = m.group(0)
            rows_x = re.search(r'<CompressLadNodes>(.*?)</CompressLadNodes>', mb, re.S).group(1).strip().splitlines()
            out = []
            ins_at = None
            for row in rows_x:
                rest = row.split(':', 1)[1]
                if ins_at is None and 'OR\tM10' in rest:
                    ins_at = len(out)
                    out.append('0,0,25,;故意破坏的注释,')
                out.append(rest)
            if ins_at is None:
                skip('R7 broken module detected by name', 'no OR row found in BreakPOU')
            else:
                nb = '\r\n'.join(f'{i}:{r}' for i, r in enumerate(out))
                mb2 = re.sub(r'(<CompressLadNodes>)(.*?)(</CompressLadNodes>)', lambda mm: mm.group(1) + '\r\n' + nb + '\r\n' + mm.group(3), mb, count=1, flags=re.S)
                lines = re.search(r'<CompressLines>(.*?)</CompressLines>', mb2, re.S).group(1).strip().splitlines()

                def remap(l, _at=ins_at):
                    k = int(l.split(':', 1)[0])
                    return f'{k + 1 if k >= _at else k}:{l.split(":", 1)[1]}'

                mb2 = re.sub(r'(<CompressLines>)(.*?)(</CompressLines>)',
                             lambda mm: mm.group(1) + '\r\n' + '\r\n'.join(remap(l) for l in lines) + '\r\n' + mm.group(3), mb2, count=1, flags=re.S)
                data['plc1/ladmodules.xmd'] = lm.replace(mb, mb2).encode('utf-8')
                with zipfile.ZipFile(Wbrk, 'w', zipfile.ZIP_DEFLATED) as zo:
                    for n, v in data.items():
                        zo.writestr(n, v)
                rows = batch(exe, [{'tool': 'xdp_compile_project', 'args': {'projectPath': str(Wbrk)}}])
                cb, _ = get(rows, 'xdp_compile_project')
                check('R7 broken module detected by name', cb.get('ok') is False and 'BreakPOU' in (cb.get('ladderCheck') or '')
                      and any(not x.get('ok') and x.get('module') == 'BreakPOU' for x in cb.get('ladderChecks', [])),
                      {'ladder': cb.get('ladderCheck'), 'checks': cb.get('ladderChecks')})

    # ---------- R11: empty IL clears module ----------
    W3 = tmpdir / 'clear.xdp'
    shutil.copyfile(W, W3)
    P3 = str(W3)
    rows = batch(exe, [
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P3, 'module': 'Motor1', 'ilCode': ''}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P3}},
        {'tool': 'xdp_read_ladder_il', 'args': {'projectPath': P3, 'module': 'Motor1', 'includeNodes': False}},
        {'tool': 'xdp_write_ladder_il', 'args': {'projectPath': P3, 'module': 'Motor1', 'ilCode': ';重建\nLD X0\nOUT M12'}},
        {'tool': 'xdp_compile_project', 'args': {'projectPath': P3}},
    ])
    e0, _ = get(rows, 'xdp_write_ladder_il', 0)
    ec, _ = get(rows, 'xdp_compile_project', 0)
    er, _ = get(rows, 'xdp_read_ladder_il')
    ew, _ = get(rows, 'xdp_write_ladder_il', 1)
    ec2, _ = get(rows, 'xdp_compile_project', 1)
    check('R11 empty IL clears module cleanly', e0.get('ok') is True and e0.get('commentRowCount') == 0 and (e0.get('rowCommentsDropped') or 0) == 3, e0)
    check('R11 compile after clear', ec.get('ok') is True and ec.get('ladderCheck') == 'OK', ec.get('ladderChecks'))
    check('R11 read cleared module = empty valid', er.get('nodeCount') == 0 and er.get('ladderToIlValid') is True, er)
    check('R11 rewrite after clear', ew.get('ok') is True and ew.get('commentRowCount') == 1 and ec2.get('ladderCheck') == 'OK', ec2.get('ladderCheck'))

    check_documentation(exe, W, tmpdir)
    print(f'\n==== {len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped ====')
    if FAIL:
        print('FAILED:', FAIL)
    if SKIP:
        print('SKIPPED:', SKIP)
    if a.keep:
        print('kept:', tmpdir)
    else:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return 0 if not FAIL else 1


def check_documentation(exe, fixture, directory):
    # Generate a small legacy-format test project. Never use proprietary project data.
    src = directory / 'source.xdp'
    dst = directory / 'documented.xdp'
    rejected = directory / 'rejected.xdp'
    with zipfile.ZipFile(fixture) as zin, zipfile.ZipFile(src, 'w', zipfile.ZIP_DEFLATED) as zout:
        for entry in zin.namelist():
            if entry == 'prjhashs.xmd':
                continue
            data = zin.read(entry)
            if entry in ('plc1/ladmodules.xmd', 'plc1/ladnodes_instlist.xmd'):
                data = data.replace(b'0,0,14,GROUP,', b'0,0,14,GROUP;0,', 1)
                data = data.replace(b'<LadNodesInstExInfoArr />', (
                    b'<LadNodesInstExInfoArr><InstExInfo><Comment>Group title</Comment>'
                    b'<IsIgnore>false</IsIgnore><InstNumber>0</InstNumber></InstExInfo></LadNodesInstExInfoArr>'), 1)
            zout.writestr(entry, data)
    initial = src.read_bytes()
    base = {'projectPath': str(src)}
    doc = {**base, 'outputPath': str(dst), 'modules': {'MAIN': {'GROUP#1': '启动 & 停止'}},
           'pouComments': {'Motor1': '电机_回零'}}
    rows = batch(exe, [
        {'tool': 'xdp_read_ladder_il', 'args': base},
        {'tool': 'xdp_patch_ladder_il', 'args': {**base, 'replacements': [{'from': 'LD SM0', 'to': 'LD SM1'}]}},
        {'tool': 'xdp_document_ladder', 'args': {**doc, 'outputPath': str(rejected), 'modules': {'MAIN': {'S987': 'invalid'}}}},
        {'tool': 'xdp_document_ladder', 'args': doc},
        {'tool': 'xdp_document_ladder', 'args': doc},
        {'tool': 'xdp_inspect_project', 'args': {'projectPath': str(dst)}},
    ])
    read, _ = get(rows, 'xdp_read_ladder_il')
    patch, _ = get(rows, 'xdp_patch_ladder_il')
    bad, _ = get(rows, 'xdp_document_ladder')
    applied, _ = get(rows, 'xdp_document_ladder', 1)
    duplicate, _ = get(rows, 'xdp_document_ladder', 2)
    info, _ = get(rows, 'xdp_inspect_project')
    check('R13 indexed rewrite rejected', 'GROUP;0' in read.get('ilCode', '') and patch.get('ok') is False
          and 'metadata' in patch.get('writeResult', {}).get('error', ''), patch.get('writeResult', {}).get('error'))
    check('R13 invalid anchor leaves no output', bad.get('ok') is False and not rejected.exists(), bad.get('error'))
    check('R13 source never modified', src.read_bytes() == initial)
    check('R13 documented copy verified', applied.get('verifiedModules') == 2 and applied.get('updated') == 1, applied.get('error'))
    check('R13 no overwrite', duplicate.get('ok') is False and dst.exists(), duplicate)
    check('R13 comments and indexed IL read back',
          ';启动 & 停止\nGROUP;0' in info.get('mainLadder', {}).get('ilCode', '')
          and any(p['name'] == 'Motor1' and p['comment'] == '电机_回零' for p in info.get('pous', [])),
          info.get('error'))


if __name__ == '__main__':
    sys.exit(main())
