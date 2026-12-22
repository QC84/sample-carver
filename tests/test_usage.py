import time

from scarve.usage import CpuMeter, expected_ram, human, used_ram


def test_expected_ram_grows_with_the_recording():
    minutes = 60 * 48000
    three, hour = expected_ram(3 * minutes, 2), expected_ram(60 * minutes, 2)
    assert human(three) == "100 MB"
    assert human(hour) == "130 MB"  # measured: about 125


def test_cpu_meter():
    meter = CpuMeter()
    time.sleep(0.1)
    assert meter.read() < 0.5
    end = time.monotonic() + 0.1
    while time.monotonic() < end:
        pass
    assert meter.read() > 0.3  # generous: the machine may be busy


def test_used_ram_and_units():
    assert 10 * 1024**2 < used_ram() < 4 * 1024**3
    assert human(1.5 * 1024**3) == "1.5 GB"
