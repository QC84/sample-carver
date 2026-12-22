import numpy as np
import pytest

from scarve.recording import BLOCK, READ_FRAMES, Recording, RecordingError


def scanned(path):
    recording = Recording(path)
    recording.scan()
    return recording


@pytest.mark.parametrize("name", ["take.flac", "take.wav"])
def test_reads_flac_and_wav(make_file, name):
    recording = scanned(make_file(name))
    assert (recording.length, recording.rate, recording.channels) == (96000, 48000, 2)
    assert not recording.cut_short


def test_the_file_is_never_changed(make_file):
    path = make_file()
    before = path.read_bytes()
    recording = scanned(path)
    recording.samples(0, 5000)
    recording.columns(0, recording.length, 100)
    assert path.read_bytes() == before


def test_samples_match_the_file_wherever_they_are_read(make_file):
    data = np.random.default_rng(1).uniform(-0.9, 0.9, (60000, 2))
    recording = scanned(make_file(data=data))
    for start, stop in [(0, 10), (30000, 30500), (30100, 30200), (59990, 60000), (5, 6)]:
        assert np.allclose(recording.samples(start, stop), data[start:stop], atol=1e-6)
    assert len(recording.samples(59990, 70000)) == 10  # past the end: what exists


def test_a_single_loud_frame_is_visible_at_every_zoom(make_file):
    # Longer than one read, so the summary is made of several parts.
    data = np.zeros((READ_FRAMES + 5000, 2))
    spike = READ_FRAMES + 1000
    data[spike, 1] = 0.8
    recording = scanned(make_file(data=data))
    for span in (len(data), 100 * BLOCK, 1000, 64, 20):
        left = max(0, min(spike - span // 2, len(data) - span))
        low, high = recording.columns(left, span, 50)
        assert high.shape == (50, 2)
        assert high[:, 1].max() == pytest.approx(0.8, abs=0.1 if span < 50 else 1e-4)
        assert high[:, 0].max() == 0 and low.min() == 0
        expected = (spike - left) / span * 50
        assert abs(int(np.argmax(high[:, 1])) - expected) <= 2


@pytest.mark.parametrize("step", [1.1, 3, 10.7, 150, 300.3, 2000])  # frames per pixel
def test_scrolling_slides_the_waveform_without_changing_it(make_file, step):
    # Found by Quentin: the waveform shimmered while a marker moved with K or I.
    data = np.random.default_rng(1).uniform(-0.9, 0.9, (300000, 2))
    recording = scanned(make_file(data=data))
    old = np.hstack(recording.columns(20 * step, 100 * step, 100))
    for scrolled in (0.1, 0.4, 0.5, 0.9, 1.3, 3.93, 15.7):  # in pixels
        new = np.hstack(recording.columns((20 + scrolled) * step, 100 * step, 100))
        moved = [d for d in range(18) if np.array_equal(new[:100 - d], old[d:])]
        assert len(moved) == 1 and abs(moved[0] - scrolled) <= 0.51


def test_mono(make_file):
    recording = scanned(make_file(data=np.zeros(1000)))
    assert recording.channels == 1
    assert recording.columns(0, 1000, 10)[0].shape == (10, 1)


def test_file_shorter_than_the_window(make_file):
    recording = scanned(make_file(data=np.full((3, 2), 0.5)))
    assert recording.columns(0, 3, 900)[1].min() == pytest.approx(0.5, abs=1e-4)


def test_cut_short_file_opens_with_what_is_there(make_file):
    data = np.random.default_rng(1).uniform(-0.5, 0.5, (400000, 2))
    path = make_file(data=data)
    whole = path.read_bytes()
    path.write_bytes(whole[:len(whole) // 2])
    recording = scanned(path)
    assert recording.cut_short
    assert 180000 < recording.length < 200000  # all of it, up to the damage


def test_refusals_say_why(make_file, tmp_path):
    empty = tmp_path / "empty.flac"
    empty.touch()
    text = tmp_path / "notes.flac"
    text.write_text("not audio at all\n" * 50)
    for path, words in [(tmp_path / "missing.flac", "doesn't exist"),
                        (tmp_path, "isn't a file"),
                        (empty, "is empty"),
                        (text, "isn't a FLAC or WAV"),
                        (make_file("six.wav", np.zeros((100, 6))), "mono and stereo")]:
        with pytest.raises(RecordingError, match=words):
            Recording(path)


def test_file_without_any_sound(make_file):
    recording = Recording(make_file("none.wav", np.zeros((0, 2))))
    with pytest.raises(RecordingError, match="no sound"):
        recording.scan()


def test_deleted_while_open_shows_something(make_file):
    path = make_file()
    recording = scanned(path)
    path.unlink()
    assert recording.samples(50000, 50100).shape == (100, 2)
