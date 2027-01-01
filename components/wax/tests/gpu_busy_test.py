"""A full shared GPU is contention (`gpu_busy`), not a failure that burns three attempts.

Regression (2026-12-17): a ComfyUI render queue held ~10 GiB of the 3090 from 14:47 to
17:40 EST. Diarization and voice-id OOMed at Sortformer/TitaNet load and recorded
`diarization_failed`/`voice_id_failed` on the 3-attempt budget; voice-id only got through
on its last attempt. Hermetic: fake pass executables and a patched nvidia-smi reading.
"""
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from wax import desktop, events, frontmatter, gpu, ledger, passes, paths, sentinel

OOM_TAIL = (" has 52.78 MiB memory in use. Including non-PyTorch memory, this process has 732.00 MiB memory "
            "in use. Of the allocated memory 469.37 MiB is allocated by PyTorch, and 6.63 MiB is reserved by "
            "PyTorch but unallocated. If reserved but unallocated memory is large try setting "
            "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True to avoid fragmentation.")


class OomClassifierTest(unittest.TestCase):
    def test_head_and_truncated_tail_both_count(self):
        self.assertTrue(gpu.is_cuda_oom("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 20.00 MiB"))
        self.assertTrue(gpu.is_cuda_oom(OOM_TAIL))  # what the 800-char tail actually kept on 2026-12-17

    def test_oom_while_moving_the_model_to_cuda_counts(self):
        # HEYMA-40 (2026-11-21, e0a98a3f): the "Torch model-conversion traceback" was an OOM
        # raised inside module._apply(convert) -> t.to(cuda), not a model bug.
        tail = ('    return t.to(\n           ^^^^^\ntorch.AcceleratorError: CUDA error: out of memory\n'
                "Search for `cudaErrorMemoryAllocation' in https://docs.nvidia.com/cuda/cuda-runtime-api/"
                "group__CUDART__TYPES.html for more information.\n"
                "For more detailed error information, run with CUDA_LOG_FILE=stderr\n")
        self.assertTrue(gpu.is_cuda_oom(tail))

    def test_other_failures_do_not(self):
        for text in ("", None, "timed ASR source identity mismatch", "Sortformer did not produce CUDA speaker turns",
                     "No space left on device"):
            self.assertFalse(gpu.is_cuda_oom(text), text)

    def test_free_mib_unknown_without_a_driver(self):
        with patch.object(gpu.subprocess, "run", side_effect=FileNotFoundError("nvidia-smi")):
            self.assertIsNone(gpu.free_mib())

    def test_bound(self):
        self.assertEqual(passes.attempt_bound("diarization_failed"), passes.DEFAULT_MAX_ATTEMPTS)
        self.assertEqual(passes.attempt_bound("gpu_busy"),
                         passes.DEFAULT_MAX_ATTEMPTS + ledger.GPU_BUSY_EXTRA_ATTEMPTS)


class GpuBusyRunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        for name, value in {"VAR": self.root / "var", "DB": self.root / "var/wax.db",
                            "ARCHIVE": self.root / "archive", "VAULT": self.root / "vault"}.items():
            self.stack.enter_context(patch.object(paths, name, value))
        for directory in (paths.VAR, paths.ARCHIVE, paths.VAULT):
            directory.mkdir(parents=True)
        self.close()
        audio = paths.ARCHIVE / "source.ogg"
        audio.write_bytes(b"preserved source audio")
        self.item = ledger.upsert_item(audio)
        self.md = paths.VAULT / "20261217-134006-rec.md"
        self.md.write_text(frontmatter.render({"wax-item-id": self.item}, "\n# Transcription\n\nHi.\n"))
        ledger.connect().execute("INSERT INTO transcripts(item_id,md_path,audio_duration,created_at) VALUES(?,?,?,?)",
                                 (self.item, str(self.md), 60, sentinel.utcnow()))
        ledger.connect().execute("INSERT INTO backups VALUES(?,?,?,?,?,?)",
                                 (self.item, "day/source.ogg", "recordings", audio.stat().st_size,
                                  sentinel.utcnow(), "size+md5"))
        oom = self.root / "oom-pass"
        oom.write_text("#!/bin/sh\necho reason_code=diarization_failed >&2\n"
                       f"echo '{OOM_TAIL}' >&2\nexit 1\n")
        oom.chmod(0o755)
        self.ran = self.root / "ran"
        ok = self.root / "ok-pass"
        ok.write_text(f"#!/bin/sh\ntouch {self.ran}\nprintf '%s\\n' '{{\"wax_ep_version\": 1}}'\n")
        ok.chmod(0o755)
        self.registry = {"diarization": {"slug": "diarization", "enabled": True, "auto": True, "version": 1,
                                         "kind": "diarization", "command": [str(oom), "{md_path}"]}}
        self.ok_command = [str(ok), "{md_path}"]
        self.stack.enter_context(patch.object(passes, "registry", side_effect=lambda: self.registry))
        self.stack.enter_context(patch.object(passes, "_run_frontmatters"))
        self.stack.enter_context(patch.object(passes, "_capture"))
        self.stack.enter_context(patch.object(events, "emit_ep_requested", return_value="command-id"))
        self.stack.enter_context(patch.object(events, "emit"))
        self.exhausted = self.stack.enter_context(patch.object(passes, "_emit_exhausted", return_value=True))

    def close(self):
        conn = getattr(ledger._local, "conn", None)
        if conn:
            conn.close()
            del ledger._local.conn

    def tearDown(self):
        self.close()
        self.stack.close()
        self.temp.cleanup()

    def row(self):
        return ledger.connect().execute(
            "SELECT state, reason_code, attempt FROM passes WHERE item_id=? AND ep_slug='diarization'",
            (self.item,)).fetchone()

    def test_an_oom_is_recorded_as_gpu_busy_and_not_exhausted_at_three(self):
        result = passes.run(self.item, "diarization", attempt=3)
        self.assertEqual(result["reason_code"], "gpu_busy")
        self.assertEqual(tuple(self.row()), ("failed", "gpu_busy", 3))
        self.exhausted.assert_not_called()
        # The sweep still re-drives it past the normal bound...
        targets = ledger.failed_passes_for_sweep(passes.DEFAULT_MAX_ATTEMPTS)
        self.assertEqual(targets, [(self.item, "diarization", 4)])
        self.assertEqual(passes.sweep_exhaustions(), [])

    def test_gpu_busy_still_dead_letters_at_its_own_bound(self):
        bound = passes.attempt_bound("gpu_busy")
        passes.run(self.item, "diarization", attempt=bound)
        self.exhausted.assert_called_once()
        self.assertEqual(ledger.failed_passes_for_sweep(passes.DEFAULT_MAX_ATTEMPTS), [])

    def test_a_real_failure_keeps_the_three_attempt_budget(self):
        self.registry["diarization"]["command"] = ["/bin/sh", "-c",
                                                   "echo reason_code=diarization_failed >&2; echo boom >&2; exit 1"]
        passes.run(self.item, "diarization", attempt=3)
        self.assertEqual(tuple(self.row()), ("failed", "diarization_failed", 3))
        self.exhausted.assert_called_once()

    def test_precheck_waits_without_loading_anything(self):
        self.registry["diarization"].update(command=self.ok_command, gpu_min_free_mib=3500)
        with patch.object(gpu, "free_mib", return_value=1200):
            result = passes.run(self.item, "diarization")
        self.assertEqual(result["reason_code"], "gpu_busy")
        self.assertIn("1200 MiB free", result["error"])
        self.assertFalse(self.ran.exists(), "the pass child must not start on a full GPU")
        self.assertEqual(frontmatter.read(self.md)[0]["wax"]["passes"]["diarization"]["reason_code"], "gpu_busy")
        with patch.object(gpu, "free_mib", return_value=9000):
            self.assertEqual(passes.run(self.item, "diarization")["state"], "completed")
        self.assertTrue(self.ran.exists())

    def test_unknown_free_memory_runs_the_pass(self):
        self.registry["diarization"].update(command=self.ok_command, gpu_min_free_mib=3500)
        with patch.object(gpu, "free_mib", return_value=None):
            self.assertEqual(passes.run(self.item, "diarization")["state"], "completed")

    def test_gpu_busy_notification_is_not_critical(self):
        desktop.clear_stage_failure()
        with patch.object(desktop, "notify", return_value=True) as notify:
            desktop.notify_stage_failure("diarization", "gpu_busy", item="x.ogg")
            desktop.notify_stage_failure("diarization", "diarization_failed", item="x.ogg")
        self.assertEqual([c.kwargs["urgency"] for c in notify.call_args_list], ["normal", "critical"])
        desktop.clear_stage_failure()


if __name__ == "__main__":
    unittest.main()
