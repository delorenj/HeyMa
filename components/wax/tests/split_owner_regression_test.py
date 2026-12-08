"""Regression proofs at real CLI process boundaries for HEYMA-18."""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

import split_live_test as live
import split_support as sup

COMP = Path(__file__).resolve().parents[1]
CLI = COMP / "bin/wax"


def test_nonparent_killed_encoder_retains_raw_and_refuses(tmp_path):
    case = live.LiveCaptureTest('test_live_split_stops_finalizes_and_holds_without_restarting')
    case.setUp()
    try:
        segdir = case.start_capture('meeting_overrun_quiet')
        assert case.ctl_fd is not None and case.encoder is not None
        os.write(case.ctl_fd, b'q')
        case.encoder.wait(timeout=15)
        before = {p.name: p.read_bytes() for p in segdir.glob('*.ogg')}
        case.encoder = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-re', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono', '-f', 'null', '-'], stdin=case.ctl_fd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(.5)
        rec = live.sentinel.read_json(live.paths.rec_path(live.RID))
        assert rec is not None
        rec.update(pid=case.encoder.pid, starttime=live.procutil.proc_starttime(case.encoder.pid))
        live.sentinel._write_json_durable(live.paths.rec_path(live.RID), rec)
        recbytes = live.paths.rec_path(live.RID).read_bytes()
        fault = tmp_path / 'fault'; fault.mkdir()
        (fault / 'sitecustomize.py').write_text('import os,sys,signal\nsys.path.insert(0,os.environ["H18_SRC"])\nfrom wax import capture,sentinel,paths\nold=capture._quit_encoder\ndef die(rid):\n ok=old(rid)\n rec=sentinel.read_json(paths.rec_path(rid))\n os.kill(int(rec["pid"]),signal.SIGKILL)\n return ok\ncapture._quit_encoder=die\n')
        env = dict(os.environ, WAX_ROOT=str(case.root), WAX_VAULT=str(case.root/'vault'), TRANSCRIPTS=str(case.root/'vault'), PYTHONPATH=str(fault), H18_SRC=str(COMP/'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, str(CLI), '--json', 'split', live.RID, '--min-quiet-s', '30', '--tail-slack-s', '10', '--min-active-s', '20', '--pad-s', '2'], env=env, capture_output=True, text=True, timeout=60)
        assert case.encoder.wait(timeout=10) == -signal.SIGKILL
        assert result.returncode == 2, result.stdout + result.stderr
        assert 'abnormal' in result.stderr
        assert not (case.root/'skipped/split'/live.RID/'split.json').exists()
        assert live.paths.rec_path(live.RID).read_bytes() == recbytes
        assert live.paths.stop_path(live.RID).is_file()
        assert live.paths.fin_path(live.RID).is_file()
        assert {p.name: p.read_bytes() for p in segdir.glob('*.ogg')} == before
    finally:
        case.doCleanups()


def test_unknown_stop_retains_raw_evidence_and_reports_uncertainty():
    case = live.LiveCaptureTest('test_live_split_stops_finalizes_and_holds_without_restarting')
    case.setUp()
    try:
        segdir = case.start_capture('meeting_overrun_quiet')
        before = {p.name: p.read_bytes() for p in sorted(segdir.glob('*.ogg'))[:-1]}
        recbytes = live.paths.rec_path(live.RID).read_bytes()
        real_await = live.capture._await_exit
        def unknown(*args, **kwargs):
            real_await(*args, **kwargs)
            return None
        with live.unittest.mock.patch.object(live.capture, '_await_exit', side_effect=unknown):
            report = live.split.run(live.RID, live.PARAMS, halt_timeout_s=30)
        assert report['capture']['encoder_stop'] == 'unknown'
        assert report['capture']['complete_original'] is False
        assert json.loads(Path(report['manifest']).read_text())['source']['complete_original'] is False
        assert 'complete original proven: no' in live.split.render(report)
        evidence = Path(report['capture']['raw_evidence'])
        assert (evidence / live.paths.rec_path(live.RID).name).read_bytes() == recbytes
        assert (evidence / live.paths.stop_path(live.RID).name).is_file()
        assert (evidence / live.paths.fin_path(live.RID).name).is_file()
        for name, content in before.items():
            assert (evidence/name).read_bytes() == content
    finally:
        case.doCleanups()


@pytest.mark.parametrize('mode', ['analyze', 'cut', 'manifest', 'no_boundary', 'receipt'])
def test_unknown_stop_post_finalize_cli_recovery(tmp_path, mode):
    case = live.LiveCaptureTest('test_live_split_stops_finalizes_and_holds_without_restarting')
    case.setUp()
    try:
        segdir = case.start_capture('meeting_overrun_quiet')
        before = {p.name: p.read_bytes() for p in sorted(segdir.glob('*.ogg'))[:-1]}
        recbytes = live.paths.rec_path(live.RID).read_bytes()
        fault = tmp_path/'fault'; fault.mkdir()
        (fault/'sitecustomize.py').write_text('''import os,sys\nsys.path.insert(0,os.environ["H18_SRC"])\nfrom wax import capture,split\nold=capture._await_exit\ndef unknown(*a,**kw):\n old(*a,**kw); return None\ndef fail(*a,**kw):\n raise RuntimeError("injected " + os.environ["H18_MODE"])\ncapture._await_exit=unknown\nmode=os.environ["H18_MODE"]\nif mode == "analyze": split.analyze_file=fail\nif mode == "cut": split.cut_parts=fail\nif mode == "manifest": split.write_manifest=fail\nif mode == "receipt":\n split.cut_parts=fail\n split._live_failure_receipt=fail\nif mode == "no_boundary":\n old_analyze=split.analyze_file\n def no_boundary(*a,**kw):\n  result=old_analyze(*a,**kw); result["found"]=False; return result\n split.analyze_file=no_boundary\n''')
        env = dict(os.environ, WAX_ROOT=str(case.root), WAX_VAULT=str(case.root/'vault'), TRANSCRIPTS=str(case.root/'vault'), PYTHONPATH=str(fault), H18_SRC=str(COMP/'src'), H18_MODE=mode, PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, str(CLI), '--json', 'split', live.RID, '--min-quiet-s', '30', '--tail-slack-s', '10', '--min-active-s', '20', '--pad-s', '2'], env=env, capture_output=True, text=True, timeout=90)
        hold = case.root/'skipped/split'/live.RID
        evidence = case.root/'recovered/orphans'/live.RID
        final = hold/'meeting-live.ogg'
        assert final.is_file() and not list((case.root/'inbox').glob('*.ogg'))
        assert (evidence/live.paths.rec_path(live.RID).name).read_bytes() == recbytes
        for name, content in before.items(): assert (evidence/name).read_bytes() == content
        for p in (live.paths.stop_path(live.RID), live.paths.fin_path(live.RID)): assert (evidence/p.name).is_file()
        if mode == 'no_boundary':
            assert result.returncode == 3, result.stderr
            report = json.loads(result.stdout)
            assert report['outcome'] == 'no_boundary'
            assert report['capture']['encoder_stop'] == 'unknown'
            assert report['capture']['complete_original'] is False
            assert report['capture']['raw_evidence'] == str(evidence)
            assert report['capture']['receipt'] == str(hold/'capture-recovery.json')
            outcome = 'no_boundary_held'
        else:
            assert result.returncode == 2, result.stdout + result.stderr
            for text in ('outcome=split_failed_held', 'encoder_stop=unknown', 'complete_original=false', str(final), str(evidence)):
                assert text in result.stderr
            outcome = 'split_failed_held'
        if mode == 'receipt':
            assert 'receipt=unavailable' in result.stderr
        else:
            receipt = json.loads((hold/'capture-recovery.json').read_text())
            assert receipt['outcome'] == outcome
            assert receipt['encoder_stop'] == 'unknown' and receipt['complete_original'] is False
            assert receipt['raw_evidence'] == str(evidence) and receipt['unsplit'] == str(final)
    finally:
        case.doCleanups()


@pytest.mark.parametrize('mode', ['before', 'after', 'direct_after'])
def test_unknown_live_submit_cli_failure_discloses_handoff(tmp_path, mode):
    case = live.LiveCaptureTest('test_live_split_stops_finalizes_and_holds_without_restarting')
    case.setUp()
    try:
        segdir = case.start_capture('meeting_overrun_quiet')
        before = {p.name: p.read_bytes() for p in sorted(segdir.glob('*.ogg'))[:-1]}
        recbytes = live.paths.rec_path(live.RID).read_bytes()
        fault = tmp_path/'fault'; fault.mkdir()
        (fault/'sitecustomize.py').write_text('''import os,sys\nsys.path.insert(0,os.environ["H18_SRC"])\nfrom wax import capture,split,rename\noldwait=capture._await_exit\ndef unknown(*a,**kw): oldwait(*a,**kw); return None\ncapture._await_exit=unknown\ndef fail(*a,**kw): raise RuntimeError("injected-submit-"+os.environ["H18_MODE"])\nif os.environ["H18_MODE"]=="before": split.submit=fail\nelse:\n old=rename.move_noclobber\n def move(src,dst,*a,**kw):\n  result=old(src,dst,*a,**kw)\n  if str(src).endswith(".submitting"): fail()\n  return result\n rename.move_noclobber=move\n''')
        env = dict(os.environ, WAX_ROOT=str(case.root), WAX_VAULT=str(case.root/'vault'), TRANSCRIPTS=str(case.root/'vault'), PYTHONPATH=str(fault), H18_SRC=str(COMP/'src'), H18_MODE=mode, PYTHONDONTWRITEBYTECODE='1')
        cli = [sys.executable, str(CLI), '--json', 'split']
        split_args = [live.RID, '--min-quiet-s', '30', '--tail-slack-s', '10', '--min-active-s', '20', '--pad-s', '2']
        clean = {k: v for k, v in env.items() if k not in ('PYTHONPATH', 'H18_SRC', 'H18_MODE')}
        if mode == 'direct_after':
            initial = subprocess.run(cli + split_args, env=env, capture_output=True, text=True, timeout=90)
            assert initial.returncode == 0, initial.stderr
            result = subprocess.run(cli + ['submit', live.RID, '1'], env=env, capture_output=True, text=True, timeout=90)
        else:
            result = subprocess.run(cli + split_args + ['--submit', '1'], env=env, capture_output=True, text=True, timeout=90)
        hold = case.root/'skipped/split'/live.RID
        manifest = hold/'split.json'
        evidence = case.root/'recovered/orphans'/live.RID
        assert result.returncode == 2 and not result.stdout, (result.stdout, result.stderr)
        for text in (live.RID, str(manifest), 'encoder_stop=unknown', 'complete_original=false', str(evidence), 'handoff may already have occurred', 'inspect manifest/receipt', 'do not blindly resubmit'):
            assert text in result.stderr
        assert (evidence/live.paths.rec_path(live.RID).name).read_bytes() == recbytes
        for name, content in before.items(): assert (evidence/name).read_bytes() == content
        for p in (live.paths.stop_path(live.RID), live.paths.fin_path(live.RID)): assert (evidence/p.name).is_file()
        doc = json.loads(manifest.read_text())
        assert doc['source']['encoder_stop'] == 'unknown' and doc['source']['complete_original'] is False
        assert doc['source']['raw_evidence'] == str(evidence)
        part = doc['segments'][0]
        inbox = list((case.root/'inbox').glob('*.ogg'))
        assert part['state'] == 'held'
        if mode == 'before':
            assert not inbox and not part.get('submit_intent')
        else:
            assert len(inbox) == 1 and part['submit_intent']['path'] == str(inbox[0])
            retry = subprocess.run(cli + ['submit', live.RID, '1'], env=clean, capture_output=True, text=True, timeout=40)
            assert retry.returncode == 0, retry.stderr
            assert len(list((case.root/'inbox').glob('*.ogg'))) == 1
            assert json.loads(manifest.read_text())['segments'][0]['state'] == 'submitted'
    finally:
        case.doCleanups()


def test_registered_direct_transcriber_settles_and_preserves_late_output(tmp_path):
    root = tmp_path/'root'; (root/'inbox').mkdir(parents=True)
    audio = root/'inbox'/'meeting.ogg'; shutil.copy2(sup.fixture_ogg('meeting_overrun_quiet'), audio)
    marker = tmp_path/'started'
    fake = tmp_path/'fake'
    fake.write_text('#!/bin/bash\ntrap \'printf late > "$TRANSCRIPTS/late.md"; exit 0\' TERM\nprintf started > "' + str(marker) + '"\nwhile :; do read -t 1 x || :; done\n')
    fake.chmod(0o755)
    env = dict(os.environ, WAX_ROOT=str(root), WAX_VAULT=str(root/'vault'), TRANSCRIPTS=str(root/'vault'), WAX_TRANSCRIBE=str(fake), PYTHONDONTWRITEBYTECODE='1')
    env.pop('PYTHONPATH', None)
    cli = [sys.executable, str(CLI)]
    direct = subprocess.Popen(cli+['--json','transcribe',str(audio)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic()+25
        while True:
            if marker.exists() and (root/'var/wax.db').exists():
                with sqlite3.connect(root/'var/wax.db') as db:
                    if db.execute('SELECT count(*) FROM item_children').fetchone()[0]:
                        break
            assert time.monotonic()<deadline and direct.poll() is None
            time.sleep(.05)
        result = subprocess.run(cli+['--json','split',str(audio),'--min-quiet-s','30','--tail-slack-s','10','--min-active-s','20','--pad-s','2','--halt-timeout-s','20'], env=env, capture_output=True, text=True, timeout=90)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)['halted_children']
        direct.communicate(timeout=20)
        assert direct.returncode != 0
        assert not list((root/'vault').glob('*.md'))
        assert list((root/'recovered/split-late').rglob('late.md'))
    finally:
        if direct.poll() is None:
            direct.kill(); direct.communicate(timeout=10)


def test_direct_spawn_before_registration_cannot_report_settled(tmp_path):
    root = tmp_path/'root'; (root/'inbox').mkdir(parents=True)
    audio = root/'inbox'/'meeting.ogg'; shutil.copy2(sup.fixture_ogg('meeting_overrun_quiet'), audio)
    fault = tmp_path/'fault'; fault.mkdir()
    (fault/'sitecustomize.py').write_text('import os,sys\nsys.path.insert(0,os.environ["H18_SRC"])\nfrom wax import fence\nold=fence._register\ndef gated(item,proc):\n open(os.environ["H18_MARK"],"w").write(str(proc.pid))\n with open(os.environ["H18_GATE"]) as f: f.read(1)\n return old(item,proc)\nfence._register=gated\n')
    gate=tmp_path/'gate'; os.mkfifo(gate)
    childgate=tmp_path/'childgate'; os.mkfifo(childgate)
    childmark=tmp_path/'childstart'
    fake=tmp_path/'fake'; fake.write_text('#!/bin/bash\nprintf started > "'+str(childmark)+'"\nread x < "'+str(childgate)+'"\nprintf late > "$TRANSCRIPTS/late.md"\nprintf "%s\\n" "$TRANSCRIPTS/late.md"\n'); fake.chmod(0o755)
    env=dict(os.environ,WAX_ROOT=str(root),WAX_VAULT=str(root/'vault'),TRANSCRIPTS=str(root/'vault'),WAX_TRANSCRIBE=str(fake),PYTHONDONTWRITEBYTECODE='1'); env.pop('PYTHONPATH',None)
    tenv=dict(env,PYTHONPATH=str(fault),H18_SRC=str(COMP/'src'),H18_MARK=str(tmp_path/'registering'),H18_GATE=str(gate))
    cli=[sys.executable,str(CLI)]
    p=subprocess.Popen(cli+['--json','transcribe',str(audio)],env=tenv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    child=None
    try:
        deadline=time.monotonic()+25
        while not ((tmp_path/'registering').exists() and childmark.exists()):
            assert time.monotonic()<deadline and p.poll() is None
            time.sleep(.05)
        child=int((tmp_path/'registering').read_text())
        result=subprocess.run(cli+['--json','split',str(audio),'--min-quiet-s','30','--tail-slack-s','10','--min-active-s','20','--pad-s','2','--halt-timeout-s','1'],env=env,capture_output=True,text=True,timeout=90)
        assert result.returncode == 2, (result.stdout,result.stderr)
        assert 'did not settle' in result.stderr
        assert audio.exists()
        assert not list((root/'skipped'/'split').glob('*/split.json'))
        # After timeout the split fence is lifted and this same operation may resume.
        # Its child remains alive; split did not falsely report settlement.
        os.kill(child, 0)
    finally:
        if child:
            try: os.kill(child, signal.SIGKILL)
            except ProcessLookupError: pass
        # Unblock the registration FIFO without risking a blocking open.
        try:
            fd=os.open(gate, os.O_WRONLY | os.O_NONBLOCK); os.write(fd,b'x'); os.close(fd)
        except OSError: pass
        try: p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill(); p.communicate(timeout=10)
