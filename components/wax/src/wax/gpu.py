"""The shared GPU, as the CUDA-strict passes (diarization, voice-id) see it.

big-chungus has one RTX 3090 and Wax does not own it. ComfyUI sizes each model
load to whatever VRAM is free, so a queue of image renders can hold ~10 GiB for
hours (2026-12-17: 14:47-17:40 EST). Ollama, Vinyl and the TTS engine take the
rest. A CUDA pass that cannot get its memory then is *busy*, not broken. It
records `gpu_busy`, and the sweep keeps re-driving it on a longer budget than a
real failure gets (ledger.GPU_BUSY_EXTRA_ATTEMPTS) instead of exhausting three
attempts in half an hour.
"""

import re
import subprocess
from typing import Optional

GPU_BUSY = "gpu_busy"

# torch's OOM message, but passes hand the runner only a stderr TAIL, and the
# tail often starts mid-message (" has 52.78 MiB memory in use. ... Of the
# allocated memory 469.37 MiB is allocated by PyTorch ..."). So the body of the
# message counts as evidence too, not just its head.
_CUDA_OOM = re.compile(
    r"CUDA out of memory|OutOfMemoryError|CUDA error: out of memory|cudaErrorMemoryAllocation"
    r"|Of the allocated memory [\d.]+ [KMG]iB is allocated by PyTorch"
    r"|PYTORCH_CUDA_ALLOC_CONF=expandable_segments",
    re.IGNORECASE)


def is_cuda_oom(text: Optional[str]) -> bool:
    """True when a pass's stderr says the GPU ran out of memory."""
    return bool(text and _CUDA_OOM.search(text))


def free_mib(index: int = 0) -> Optional[int]:
    """Free VRAM on GPU `index` in MiB, or None when it cannot be measured (no driver, no GPU).

    None means "unknown, go ahead": the pass then finds out for itself, and an
    OOM is still classified as `gpu_busy`.
    """
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--id={index}", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return int(out.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None
