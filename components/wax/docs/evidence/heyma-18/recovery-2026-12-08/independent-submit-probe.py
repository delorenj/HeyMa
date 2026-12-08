import json, os, subprocess, sys
from pathlib import Path
import pytest
COMP=Path('/home/delorenj/HeyMa/.worktrees/fix-heyma-18-preserve-recovery-20261208/components/wax')
sys.path[:0]=[str(COMP/'tests'),str(COMP/'src')]
import split_live_test as live

@pytest.mark.parametrize('mode', ['run_before','run_after','direct_before','direct_after','run_unreadable'])
def test_cli_submit_discloses_uncertainty(tmp_path, mode):
    case=live.LiveCaptureTest('test_live_split_stops_finalizes_and_holds_without_restarting'); case.setUp()
    try:
        segdir=case.start_capture('meeting_overrun_quiet')
        before={p.name:p.read_bytes() for p in sorted(segdir.glob('*.ogg'))[:-1]}
        rec=live.paths.rec_path(live.RID).read_bytes()
        fault=tmp_path/'fault';fault.mkdir()
        (fault/'sitecustomize.py').write_text('''import os,sys\nsys.path.insert(0,os.environ['H18_SRC'])\nfrom wax import capture,split,rename,sentinel\noldwait=capture._await_exit\ndef unknown(*a,**kw): oldwait(*a,**kw); return None\ncapture._await_exit=unknown\nmode=os.environ['H18_MODE']\ndef fail(*a,**kw): raise RuntimeError('independent-fault-'+mode)\nif mode.endswith('before') or mode == 'run_unreadable': split._submit_locked=fail\nif mode.endswith('after'):\n old=rename.move_noclobber\n def move(src,dst,*a,**kw):\n  r=old(src,dst,*a,**kw)\n  if str(src).endswith('.submitting'): fail()\n  return r\n rename.move_noclobber=move\nif mode=='run_unreadable':\n oldread=sentinel.read_json\n def read(path,*a,**kw):\n  if str(path).endswith('split.json') and sys._getframe(1).f_code.co_name == '_submit_error': raise OSError('injected manifest read failure')\n  return oldread(path,*a,**kw)\n sentinel.read_json=read\n''')
        env=dict(os.environ,WAX_ROOT=str(case.root),WAX_VAULT=str(case.root/'vault'),TRANSCRIPTS=str(case.root/'vault'),PYTHONPATH=str(fault),H18_SRC=str(COMP/'src'),H18_MODE=mode,PYTHONDONTWRITEBYTECODE='1')
        cli=[sys.executable,str(COMP/'bin/wax'),'--json','split']
        args=[live.RID,'--min-quiet-s','30','--tail-slack-s','10','--min-active-s','20','--pad-s','2']
        if mode.startswith('direct_'):
            start=subprocess.run(cli+args,env=env,capture_output=True,text=True,timeout=90)
            assert start.returncode==0,(start.stdout,start.stderr)
            result=subprocess.run(cli+['submit',live.RID,'1'],env=env,capture_output=True,text=True,timeout=90)
        else: result=subprocess.run(cli+args+['--submit','1'],env=env,capture_output=True,text=True,timeout=90)
        hold=case.root/'skipped/split'/live.RID; manifest=hold/'split.json'; evidence=case.root/'recovered/orphans'/live.RID
        assert result.returncode==2 and result.stdout.strip()=='',(result.stdout,result.stderr)
        for text in (live.RID,str(manifest),'encoder_stop=unknown','complete_original=false',str(evidence),'handoff may already have occurred','inspect manifest/receipt','inbox/ledger','do not blindly resubmit','independent-fault-'+mode): assert text in result.stderr,(text,result.stderr)
        assert (hold/'meeting-live.ogg').is_file()
        for name,data in before.items(): assert (evidence/name).read_bytes()==data
        assert (evidence/live.paths.rec_path(live.RID).name).read_bytes()==rec
        for p in (live.paths.stop_path(live.RID),live.paths.fin_path(live.RID)): assert (evidence/p.name).is_file()
        doc=json.loads(manifest.read_text()); assert doc['source']['raw_evidence']==str(evidence) and doc['source']['complete_original'] is False
        files=list((case.root/'inbox').glob('*.ogg')); part=doc['segments'][0]
        if mode.endswith('after'):
            assert len(files)==1 and part['state']=='held' and part['submit_intent']['path']==str(files[0])
            # Inspect the recorded identity first; only then request reconciliation.
            anchor=hold/f".submit-{part['index']}.anchor"; st=anchor.stat(); assert (st.st_dev,st.st_ino)==(part['submit_intent']['dev'],part['submit_intent']['ino'])==(files[0].stat().st_dev,files[0].stat().st_ino)
            clean={k:v for k,v in env.items() if k not in ('PYTHONPATH','H18_SRC','H18_MODE')}
            retry=subprocess.run(cli+['submit',live.RID,'1'],env=clean,capture_output=True,text=True,timeout=40)
            assert retry.returncode==0,(retry.stdout,retry.stderr)
            assert len(list((case.root/'inbox').glob('*.ogg')))==1
        else: assert not files
        print('PROVED',mode,'exit',result.returncode,'closed_segments',len(before),'inbox_after_failure',len(files),'stderr',result.stderr.strip())
    finally: case.doCleanups()
