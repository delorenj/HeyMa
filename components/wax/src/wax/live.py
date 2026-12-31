"""Read-only, ephemeral speech tap on the current capture."""
import datetime as dt
import io
import json
import os
import select
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from collections import deque

from . import paths, sentinel, split, state

RATE = 16000
FRAME = 1600  # 100 ms
FLOOR = 300  # frames of recent loudness the room's own level is read from
LEAD = 3  # frames kept from before the first loud one, so its first sound isn't cut
CLICK = 2  # a phrase with fewer loud frames than this is a click or a key press


def _quiet():
    """Until a room has been heard for a while, assume it is a quiet one."""
    return deque([-60.0] * (FLOOR // 10 + 1), maxlen=FLOOR)


def _decode(path):
    # A growing Ogg may end in an incomplete page. ffmpeg still returns all
    # complete packets before it; neither that nor a vanished file is fatal.
    try:
        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                                 "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        return None  # ffmpeg never got to it: worth another try


def _post(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(RATE)
        wav.writeframes(pcm)
    boundary = "wax-live-phrase-boundary"
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\nverbose_json\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="phrase.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode() + out.getvalue() + f'\r\n--{boundary}--\r\n'.encode()
    url = os.environ.get("WAX_LIVE_ASR_URL", "http://127.0.0.1:8766/v1/audio/transcriptions")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("WAX_LIVE_ASR_URL must use local HTTP")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return str(json.load(response).get("text") or "").strip()


def run(*, follow=False, since=0):
    stopped = False
    def stop(_sig, _frame):
        nonlocal stopped
        stopped = True
    old = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT)}
    def emit(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)
    current = None
    positions = {}
    completed = set()
    buffer = b""
    cursor = 0
    phrase = []
    phrase_start = 0
    last_voice = 0
    loud = 0
    recent = _quiet()
    lead = deque(maxlen=LEAD)
    outage = False
    started = None
    last_at = None
    last_state = None

    def deliver(end):
        nonlocal phrase, outage, last_at
        if not phrase:
            return
        pcm = b"".join(phrase)
        phrase = []
        if loud < CLICK:
            return
        try:
            text = _post(pcm)
            outage = False
        except (OSError, ValueError, urllib.error.URLError) as exc:
            if not outage:
                emit({"type": "error", "message": f"live ASR unavailable: {exc}"})
                outage = True
            return
        if not text:
            return
        at = started + dt.timedelta(seconds=end / RATE)
        if last_at is not None:
            at = max(at, last_at)
        last_at = at
        emit({"type": "speech", "rid": current, "start": round(phrase_start / RATE, 3),
              "end": round(end / RATE, 3), "at": at.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "text": text})

    def consume(data, flush=False):
        nonlocal buffer, cursor, phrase_start, last_voice, phrase, loud
        buffer += data
        size = FRAME * 2
        while len(buffer) >= size:
            frame, buffer = buffer[:size], buffer[size:]
            # Reuse split's established RMS frame analyzer.
            levels = split._Levels(); levels.feed(frame)
            db = float(levels.result()[0].mean())
            # Every frame counts, loud ones too: a noisy room must raise its own
            # floor. Speech has enough gaps to keep the tenth percentile low; the
            # cap is for a voice that has none.
            recent.append(db)
            floor = min(-40.0, sorted(recent)[len(recent) // 10])
            active = db > max(-50.0, floor + 9.0)
            if active:
                if not phrase:
                    phrase = list(lead)
                    phrase_start = cursor - len(lead) * FRAME
                    loud = 0
                loud += 1
                last_voice = cursor + FRAME
            if phrase or active:
                phrase.append(frame)
                lead.clear()
            else:
                lead.append(frame)
            cursor += FRAME
            # Someone who goes on and on is cut at the next breath, not mid-word.
            quiet, length = cursor - last_voice, cursor - phrase_start
            if phrase and (quiet >= int(.6 * RATE) or (length >= 8 * RATE and quiet >= 2 * FRAME)
                           or length >= 15 * RATE):
                deliver(cursor)
        if flush and phrase:
            deliver(cursor)

    def follow_segments():
        """Hear whatever the recording's files hold beyond what was already heard."""
        files = sentinel.segments(current)
        for p in files:
            if p.name in completed:
                continue
            data = _decode(p)
            if data is None:
                return  # in order or not at all
            n = positions.get(p.name, 0)
            if len(data) // 2 > n:
                consume(data[n * 2:])
                positions[p.name] = len(data) // 2
            if p != files[-1]:
                completed.add(p.name)

    first = True
    try:
        while not stopped:
            snap = state.stream_state(run_preflight=False)
            rid = snap.get("rid") if snap["state"] == "recording" else None
            # After a stop the encoder still writes its last words.
            finalizing = bool(current) and not rid and snap["state"] == "not-ready" and snap.get("rid") == current
            if current and current != rid:
                follow_segments()
                if finalizing and follow and sentinel.segments(current):
                    time.sleep(.2)
                    continue
                consume(b"", flush=True)
                current = None
            new_state = (bool(rid), rid)
            if new_state != last_state:
                emit({"type": "state", "recording": bool(rid), **({"rid": rid} if rid else {})})
                last_state = new_state
            if rid != current and rid:
                current = rid; positions = {}; completed = set(); buffer = b""; phrase = []; recent = _quiet(); lead.clear()
                rec = sentinel.read_json(paths.rec_path(rid)) or {}
                try:
                    started = dt.datetime.fromisoformat(rec["started_at"].replace("Z", "+00:00"))
                    if started.tzinfo is None: started = started.replace(tzinfo=dt.timezone.utc)
                    started = started.astimezone(dt.timezone.utc)
                except (KeyError, ValueError, TypeError):
                    started = dt.datetime.now(dt.timezone.utc)
                last_at = None
                cursor = 0
                files = sentinel.segments(rid) if first else []
                if files:
                    # Only as many files as `since` asks for: a recording can be a day long.
                    want = int(since * RATE)
                    data = []
                    while files and (not data or sum(len(d) // 2 for _, d in data) < want):
                        p = files.pop()
                        data.insert(0, (p, _decode(p) or b""))
                    completed.update(p.name for p in files)
                    # The muxer cuts every file to the same length, so one tells for all.
                    cursor = len(files) * len(_decode(files[0]) or b"") // 2 if files else 0
                    skip = max(0, sum(len(d) // 2 for _, d in data) - want)
                    cursor += skip
                    for p, d in data:
                        n = min(skip, len(d) // 2); skip -= n
                        positions[p.name] = len(d) // 2
                        consume(d[n * 2:])
                    completed.update(p.name for p, _ in data[:-1])
            if current:
                follow_segments()
            first = False
            if not follow:
                consume(b"", flush=True)
                break
            # A closed pipe should end even while no recording produces output.
            poller = select.poll()
            poller.register(sys.stdout.fileno(), select.POLLERR | select.POLLHUP)
            if poller.poll(1000 if current else 2000):
                break
        return 0
    except BrokenPipeError:
        # Suppress the interpreter's final flush of a broken pipe.
        sys.stdout = open(os.devnull, "w")
        return 0
    finally:
        for sig, handler in old.items(): signal.signal(sig, handler)
