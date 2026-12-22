import os

import numpy as np
import pytest
import soundfile as sf

# Qt draws into memory instead of on a screen. Must be set before Qt starts.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

RATE = 48000


@pytest.fixture
def make_file(tmp_path):
    """Write a sound file; by default 2 s of stereo with L and R out of step."""
    def make(name="take.flac", data=None, rate=RATE):
        if data is None:
            t = np.arange(2 * rate) / rate
            data = np.column_stack([0.5 * np.sin(2 * np.pi * 110 * t),
                                    0.5 * np.sin(2 * np.pi * 110 * t + 0.4)])
        path = tmp_path / name
        sf.write(path, data, rate, subtype="PCM_24")
        return path
    return make
