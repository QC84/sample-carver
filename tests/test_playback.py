"""A fake `pacat` stands in for the real one: it writes down what it is given,
at the speed of real sound, and says how much it "played"."""

import os
import re
import stat
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from scarve import playback
from scarve.playback import Player, Prepared, to_24_bits
from scarve.recording import Recording

FAKE_PACAT = """#!{python}
import os, re, sys, time
args = " ".join(sys.argv)
rate = int(re.search(r"--rate=(\\d+)", args)[1])
frame = 3 * int(re.search(r"--channels=(\\d+)", args)[1])
heard = open({folder!r} + "/heard.raw", "ab")
open({folder!r} + "/args", "w").write(args)
total, started = 0, time.monotonic()
while data := os.read(0, 4096):
    heard.write(data)
    heard.flush()
    total += len(data)
    played = max(0.0, total / frame / rate - 0.5)  # half a second in advance
    time.sleep(max(0, started + played - time.monotonic()))
    os.write(2, b"Time: %.3f sec; Latency: 500000 usec.  \\r" % (time.monotonic() - started))
time.sleep(max(0, started + total / frame / rate - time.monotonic()))
"""


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    (tmp_path / "bin").mkdir()


@pytest.fixture
def pacat(tmp_path):
    def install(text):
        program = tmp_path / "bin" / "pacat"
        program.write_text(text)
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
    install(FAKE_PACAT.format(python=sys.executable, folder=str(tmp_path)))
    return install


@pytest.fixture
def prepare(make_file):
    made = []

    def prepare_(start=0, end=None, path=None):
        recording = Recording(path or make_file())
        recording.scan()
        sound = Prepared(recording, start, end or recording.length)
        sound._thread.join()
        made.append(sound)
        return sound
    yield prepare_
    for sound in made:
        sound.close()


def wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.01)


def content(sound):
    return os.pread(sound.file.fileno(), 10**8, 0)


# ---- preparing ----------------------------------------------------------

@pytest.mark.parametrize("subtype", ["PCM_16", "PCM_24"])
def test_the_slice_is_copied_exactly(prepare, tmp_path, subtype):
    values = np.random.default_rng(1).integers(-2**31, 2**31, (5000, 2), dtype=np.int32)
    values &= ~0xFFFF if subtype == "PCM_16" else ~0xFF
    sf.write(tmp_path / "x.wav", values, 48000, subtype=subtype)
    sound = prepare(100, 4000, tmp_path / "x.wav")
    assert sound.ready and sound.progress == 1
    kept = np.frombuffer(content(sound), np.uint8).reshape(-1, 3)
    expected = values[100:4000].reshape(-1, 1).view(np.uint8)[:, 1:]
    assert np.array_equal(kept, expected)


def test_decimal_recordings_are_converted_and_never_wrap_around(prepare, tmp_path):
    data = np.array([0.0, 0.5, -0.5, 1.7, -1.7, np.nan], np.float32)
    assert to_24_bits(data) == b"".join(
        v.to_bytes(3, "little", signed=True)
        for v in (0, 2**22, -2**22, 2**23 - 1, -2**23, 0))
    sf.write(tmp_path / "f.wav", data[:3], 48000, subtype="FLOAT")
    assert content(prepare(path=tmp_path / "f.wav")) == to_24_bits(data[:3])


def test_the_temporary_file_has_no_name(prepare):
    sound = prepare()
    assert sound.ready
    assert list(playback.cache_dir().iterdir()) == []


def test_a_nearly_full_disk_is_refused(prepare, monkeypatch):
    monkeypatch.setattr(playback.shutil, "disk_usage",
                        lambda folder: SimpleNamespace(free=10 * 1024**2))
    sound = prepare()
    assert not sound.ready and "Not enough disk space" in sound.error


def test_a_deleted_recording_is_explained(make_file):
    recording = Recording(make_file())
    recording.scan()
    recording.path.unlink()
    sound = Prepared(recording, 0, 100)
    sound._thread.join()
    assert not sound.ready and "doesn't exist" in sound.error


def test_an_unexpected_error_does_not_wait_forever(prepare, monkeypatch, capfd):
    def fail(self):
        raise ValueError("a surprise")
    monkeypatch.setattr(Prepared, "_write", fail)
    sound = prepare()
    assert not sound.ready and "can't be prepared" in sound.error
    assert "a surprise" in capfd.readouterr().err  # for the terminal


def test_a_damaged_recording_plays_up_to_the_damage(prepare, make_file):
    noise = np.random.default_rng(1).uniform(-0.5, 0.5, (400000, 2))
    path = make_file("cut.flac", noise)
    path.write_bytes(path.read_bytes()[:path.stat().st_size // 2])
    sound = prepare(path=path)
    assert sound.recording.cut_short
    assert sound.ready and len(content(sound)) == sound.recording.length * 6


# ---- playing ------------------------------------------------------------

def heard(tmp_path):
    return (tmp_path / "heard.raw").read_bytes() if (tmp_path / "heard.raw").exists() else b""


def test_plays_from_the_origin_to_the_end(prepare, pacat, tmp_path):
    sound = prepare(1000, 21000)
    player = Player(sound, 5000, loop=False)
    wait_for(lambda: player.finished)
    assert player.error is None
    assert heard(tmp_path) == content(sound)[4000 * 6:]
    assert re.search("--format=s24le --rate=48000 --channels=2", (tmp_path / "args").read_text())


@pytest.mark.parametrize("length", [1, 100, 30000])
def test_loops_without_a_gap(prepare, pacat, tmp_path, length):
    sound = prepare(1000, 1000 + length)
    player = Player(sound, 1000, loop=True)
    wait_for(lambda: len(heard(tmp_path)) > 70000 * 6)
    player.stop()
    played, once = heard(tmp_path), content(sound)
    assert played == (once * (len(played) // len(once) + 1))[:len(played)]


def test_loop_can_be_turned_off_and_on_while_playing(prepare, pacat, tmp_path):
    sound = prepare(0, 60000)  # 1.25 s
    player = Player(sound, 0, loop=True)
    wait_for(lambda: player._given > 60000)
    player.loop = False
    wait_for(lambda: player._given == 120000)
    player.loop = True  # everything was given to pacat, but it is still playing
    wait_for(lambda: player._given > 120000)
    player.loop = False
    wait_for(lambda: player.finished)
    assert heard(tmp_path) == content(sound) * 3


def test_the_last_seconds_never_loop(prepare, pacat):
    player = Player(prepare(0, 10000), 5000, loop=True, can_loop=False)
    wait_for(lambda: player.finished)
    assert player._given == 5000


def test_the_cursor_follows_the_sound(prepare, pacat):
    sound = prepare(10000, 20000)
    player = Player(sound, 15000, loop=True)
    player.stop()  # from here on, only this test says what was heard
    player._given = 10**6
    for seconds, frame in ((0, 15000), (0.1, 19800), (5000 / 48000, 10000), (0.25, 17000)):
        player._heard = seconds, time.monotonic() - seconds
        assert frame <= player.position < frame + 480  # it goes on by the clock


@pytest.fixture
def clock(monkeypatch):
    """Time that only goes by when the test says so."""
    now = SimpleNamespace(time=1000.0)
    monkeypatch.setattr(playback, "time", SimpleNamespace(
        monotonic=lambda: now.time, sleep=time.sleep))
    return now


def test_uneven_reports_do_not_shake_the_cursor(prepare, clock):
    # Measured with PipeWire: reports are up to 20 ms early or late.
    player = Player(prepare(), 0, loop=True)  # there is no pacat here: only the clock
    player._given = 10**9
    random = np.random.default_rng(1)
    steps, previous = [], 0
    for picture in range(1, 600):
        clock.time += 1 / 60
        if picture % 3 == 0:
            player._report(picture / 60 + random.uniform(-0.02, 0.02), clock.time)
        steps.append(player.position - previous)
        previous = player.position
        if picture == 90:
            steps.clear()  # the first second and a half may still adjust
    in_time = [step % 96000 for step in steps]
    assert min(in_time) > 650 and max(in_time) < 950  # a perfect step is 800 frames
    assert previous == pytest.approx(599 * 800 % 96000, abs=480)  # and 10 ms at most off


def test_a_stuck_sound_stops_the_cursor(prepare, clock):
    player = Player(prepare(), 0, loop=False)
    player._given = 10**9
    player._report(0.5, clock.time)
    clock.time += 5
    assert player.position == 0.75 * 48000
    player._report(0.6, clock.time)  # it goes on, much later: back to the right place
    assert player.position == pytest.approx(0.6 * 48000, abs=1)


def test_stops_at_once(prepare, pacat):
    player = Player(prepare(), 0, loop=True)
    wait_for(lambda: player._heard)
    started = time.monotonic()
    player.stop()
    assert time.monotonic() - started < 0.3
    assert player._pacat.returncode is not None and player.error is None


def test_missing_pacat_is_named(prepare):
    player = Player(prepare(), 0, loop=False)
    assert player.finished and "sudo apt install pulseaudio-utils" in player.error
    player.stop()


def test_a_sound_system_that_stops_is_explained(prepare, pacat):
    pacat("#!/bin/sh\necho 'Connection failure: Connection terminated' >&2\nexit 1\n")
    player = Player(prepare(), 0, loop=True)
    wait_for(lambda: player.finished)
    assert "sound system stopped" in player.error and "pacat" not in player.error
    assert "Connection terminated" in player.detail
    player.stop()
