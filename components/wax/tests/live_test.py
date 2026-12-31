"""Live tap tests: only synthetic recordings and an ephemeral local server."""
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from wax import procutil

CLI = Path(__file__).resolve().parents[1] / 'bin/wax'
RID = '20261230-120000-abcdef'


class ASR(BaseHTTPRequestHandler):
    calls = []
    def do_POST(self):
        data = self.rfile.read(int(self.headers['Content-Length']))
        self.calls.append(data)
        body = b'{"text":"synthetic speech","duration_seconds":1}'
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *args):
        pass


def test_synthetic_lookback_and_silence(tmp_path):
    root = tmp_path / 'root'; stream = root / 'stream'; segs = stream / (RID + '.segs'); segs.mkdir(parents=True)
    for idx, source in enumerate(['sine=frequency=440:duration=1', 'anullsrc=r=48000:cl=mono:d=1']):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', source, '-c:a', 'libopus', str(segs / f'seg-{idx:05}.ogg')], check=True)
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-re', '-f', 'lavfi', '-i', 'anullsrc', '-f', 'null', '-'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = ThreadingHTTPServer(('127.0.0.1', 0), ASR); ASR.calls = []
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        time.sleep(.3)
        (stream / (RID + '.rec.json')).write_text(json.dumps({'pid': enc.pid, 'starttime': procutil.proc_starttime(enc.pid), 'boot_id': procutil.boot_id(), 'started_at':'2026-12-30T12:00:00Z'}))
        env = dict(os.environ, WAX_ROOT=str(root), WAX_VAULT=str(tmp_path/'vault'), TRANSCRIPTS=str(tmp_path/'vault'), WAX_LIVE_ASR_URL=f'http://127.0.0.1:{server.server_port}/v1/audio/transcriptions')
        def run(seconds):
            p = subprocess.run([sys.executable, str(CLI), 'live', '--since', str(seconds)], env=env, text=True, capture_output=True, timeout=30)
            assert p.returncode == 0, p.stderr
            return [json.loads(line) for line in p.stdout.splitlines()]
        events = run(10)
        assert events[0] == {'type':'state','recording':True,'rid':RID}
        assert any(x['type'] == 'speech' and x['text'] == 'synthetic speech' for x in events)
        assert len(ASR.calls) == 1 and b'RIFF' in ASR.calls[0] and b'verbose_json' in ASR.calls[0]
        events = run(.5)
        assert not any(x['type'] == 'speech' for x in events)
        assert len(ASR.calls) == 1
    finally:
        enc.terminate(); enc.wait(timeout=5); server.shutdown(); server.server_close(); thread.join()


def test_idle_follow_exits_on_sigterm(tmp_path):
    env = dict(os.environ, WAX_ROOT=str(tmp_path/'root'), WAX_VAULT=str(tmp_path/'vault'), TRANSCRIPTS=str(tmp_path/'vault'))
    p = subprocess.Popen([sys.executable, str(CLI), 'live', '--follow'], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert json.loads(p.stdout.readline()) == {'type':'state', 'recording':False}
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=5)
    assert p.returncode == 0 and not out and not err


def test_follow_growing_capture_boundary_outage_and_vanishing(tmp_path):
    root = tmp_path/'root'; stream = root/'stream'; segdir = stream/(RID+'.segs'); segdir.mkdir(parents=True)
    # The real segment muxer runs in real time, with speech-like tones separated
    # by silence and short boundaries so both the growing and closed paths run.
    source = 'sine=frequency=440:duration=1,apad=pad_dur=1'
    command = ['ffmpeg','-v','error','-re','-f','lavfi','-i',source,
               '-c:a','libopus','-f','segment','-segment_time','1',
               '-segment_format','ogg','-segment_format_options','flush_packets=1',
               '-reset_timestamps','1',str(segdir/'seg-%05d.ogg')]
    enc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(.2)
    (stream/(RID+'.rec.json')).write_text(json.dumps({'pid':enc.pid,'starttime':procutil.proc_starttime(enc.pid),'boot_id':procutil.boot_id(),'started_at':'2026-12-30T12:00:00Z'}))
    # Reserve a port with no listener to exercise an outage without external IO.
    import socket
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]; sock.close()
    env = dict(os.environ, WAX_ROOT=str(root), WAX_VAULT=str(tmp_path/'vault'), TRANSCRIPTS=str(tmp_path/'vault'), WAX_LIVE_ASR_URL=f'http://127.0.0.1:{port}/transcribe')
    tap = subprocess.Popen([sys.executable,str(CLI),'live','--follow','--since','10'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        enc.wait(timeout=10)
        time.sleep(3)
        # Finalization can remove the whole stream at any instant.
        import shutil
        shutil.rmtree(segdir); (stream/(RID+'.rec.json')).unlink()
        time.sleep(2)
        tap.send_signal(signal.SIGTERM)
        out, err = tap.communicate(timeout=6)
        events = [json.loads(line) for line in out.splitlines()]
        assert tap.returncode == 0, err
        assert events[0]['recording'] is True
        assert sum(x['type'] == 'error' for x in events) == 1
        assert any(x['type']=='state' and not x['recording'] for x in events)
    finally:
        if tap.poll() is None: tap.kill(); tap.communicate()
        if enc.poll() is None: enc.kill(); enc.wait()
