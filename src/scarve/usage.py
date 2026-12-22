"""How much CPU and RAM scarve uses, and how much it expects to use."""

import os
import time
from pathlib import Path

from .recording import BLOCK

BASE_RAM = 100 * 1024**2  # measured: Python, Qt and an average window


def expected_ram(frames: int, channels: int) -> int:
    """In bytes. The sound itself stays on disk, only a summary is in RAM."""
    summary = frames / BLOCK * channels * 2 * 4  # lowest and highest, 4 bytes each
    ram = BASE_RAM + 1.5 * summary  # the summary briefly exists almost twice
    return round(ram / 10 / 1024**2) * 10 * 1024**2  # to 10 MB: it's an estimate


def available_ram() -> int | None:
    """Memory the kernel says new programs can have, in bytes."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024  # the value is in kB
    except OSError:
        pass
    return None


def used_ram() -> int:
    """Memory this process holds right now, in bytes."""
    pages = int(Path("/proc/self/statm").read_text().split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE")


def human(n: float) -> str:
    """Format a byte count, e.g. 48234496 -> "46 MB"."""
    if n >= 1024**3:
        return f"{n / 1024**3:.1f} GB"
    return f"{n / 1024**2:.0f} MB"


class CpuMeter:
    """CPU seconds used / real seconds gone by = share of one CPU core."""

    def __init__(self) -> None:
        self._wall, self._cpu = time.monotonic(), time.process_time()

    def read(self) -> float:
        """The share since the last read, e.g. 0.15 for 15% of a core."""
        wall, cpu = time.monotonic(), time.process_time()
        share = (cpu - self._cpu) / max(1e-6, wall - self._wall)
        self._wall, self._cpu = wall, cpu
        return share
