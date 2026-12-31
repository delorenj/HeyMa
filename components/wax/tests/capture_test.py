import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from wax import capture


class CaptureTest(unittest.TestCase):
    def test_inflight_segment_is_decodable(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "seg-%05d.ogg"
            argv = capture._ffmpeg_argv("unused", out, "test", channels=1, rate=48000, bitrate="32k")
            argv = argv[argv.index("ffmpeg"):]
            pos = argv.index("-f")
            argv[pos:pos + 4] = ["-re", "-f", "lavfi", "-i", "sine=frequency=440"]
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                segment = Path(temp) / "seg-00000.ogg"
                deadline = time.monotonic() + 8
                decoded = b""
                while time.monotonic() < deadline and not decoded:
                    if segment.exists():
                        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(segment),
                                                 "-f", "s16le", "-"], capture_output=True, timeout=5)
                        decoded = result.stdout
                    if not decoded:
                        time.sleep(0.25)
                self.assertTrue(decoded, "unfinished segment should yield PCM before encoder exits")
                self.assertIsNone(proc.poll())
            finally:
                if proc.stdin:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
                proc.wait(timeout=10)
                if proc.stdin:
                    proc.stdin.close()

    def test_quiesce_is_successful_when_idle(self):
        with patch.object(capture.sentinel, "list_captures", return_value=[]):
            self.assertEqual(capture.quiesce(), {"action": "idle", "state": "ready"})

    def test_quiesce_stops_the_active_recording(self):
        rid = "20260822-133309-test"
        stopped = {"rid": rid, "path": "/tmp/recovered.ogg", "duration_s": 12.0}
        with patch.object(capture.sentinel, "list_captures", return_value=[rid]), \
                patch.object(capture.state, "stream_state", return_value={
                    "state": "recording", "rid": rid,
                }), \
                patch.object(capture, "stop", return_value=stopped) as stop:
            result = capture.quiesce()

        stop.assert_called_once_with(rid)
        self.assertEqual(result, {"action": "stopped", **stopped})

    def test_quiesce_never_automatically_salvages_an_error(self):
        rid = "20260822-133309-test"
        with patch.object(capture.sentinel, "list_captures", return_value=[rid]), \
                patch.object(capture.state, "stream_state", return_value={
                    "state": "error-partial", "cause_code": "uninstructed_exit", "rid": rid,
                }), \
                self.assertRaisesRegex(capture.CaptureError, "refusing automatic"):
            capture.quiesce()


if __name__ == "__main__":
    unittest.main()
