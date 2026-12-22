import errno
import os
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from scarve import library
from scarve.library import (
    KnownTags,
    Saver,
    default_name,
    remove_dead_links,
    remove_leftovers,
    safe_name,
    split_tags,
    typed_tags,
)
from scarve.playback import Prepared
from scarve.recording import Recording


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    path = tmp_path / "library" / "all"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def library_(folder):
    return folder.parent


@pytest.fixture
def save(make_file, folder):
    sounds = []

    def save_(name="kick", tags=(), start=1000, end=50000, path=None):
        recording = Recording(path or make_file())
        recording.scan()
        sounds.append(Prepared(recording, start, end))
        saver = Saver(sounds[-1], folder.parent, name, list(tags))
        saver.wait()
        return saver
    yield save_
    for sound in sounds:
        sound.close()


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_the_sample_is_exactly_the_slice(save, make_file):
    noise = np.random.default_rng(1).integers(-2**23, 2**23, (60000, 2), dtype=np.int32) << 8
    path = make_file("noise.flac", noise)
    saver = save("Dusty Break", ["drums", "lo fi"], 1000, 50000, path)
    assert saver.error is None and saver.path.name == "Dusty-Break.flac"
    data, rate = sf.read(saver.path, dtype="int32")
    assert rate == 48000 and np.array_equal(data, noise[1000:50000])
    with sf.SoundFile(saver.path) as file:
        assert (file.subtype, file.title, file.genre) == ("PCM_24", "Dusty Break", "drums; lo fi")
        assert file.comment == "From noise.flac, 0:00.021 to 0:01.042"


def test_mono_stays_mono(save, make_file):
    saver = save(path=make_file("mono.wav", np.zeros(60000)))
    assert sf.info(saver.path).channels == 1


def test_nothing_is_ever_overwritten(save, folder):
    (folder / "kick.flac").write_text("precious")
    assert save().path.name == "kick-2.flac"
    assert save().path.name == "kick-3.flac"
    assert (folder / "kick.flac").read_text() == "precious"


@pytest.mark.parametrize("name, stem", [
    ("a/b", "a-b"), ("../../etc", "etc"), (".hidden", "hidden"), ("été 🥁", "été-🥁"),
    ('w:h?a*t"<>|\\', "w-h-a-t"), ("...", "sample"), ("line\nbreak", "line-break")])
def test_any_name_makes_a_usable_file_name(name, stem):
    assert (safe_name(name) or "sample") == stem


def test_a_very_long_name_is_cut(save):
    saver = save("é" * 300, ["drums"])
    assert saver.path.name == "é" * 100 + ".flac"


@pytest.mark.parametrize("typed, file", [
    ("kick.flac", "kick.flac"), ("kick.WAV", "kick.flac"), ("v1.2", "v1.2.flac")])
def test_a_typed_extension_is_not_doubled(save, typed, file):
    saver = save(typed)
    assert saver.path.name == file
    with sf.SoundFile(saver.path) as sound:
        assert sound.title == file.removesuffix(".flac")


def test_split_tags():
    assert split_tags(" Drums, lo   fi,,DRUMS;kick, ") == ["drums", "lo fi", "kick"]
    assert split_tags(" ") == []


def test_a_space_ends_a_typed_tag():
    assert typed_tags(" Lo-fi  drums, kick;\tdrums ") == ["lo-fi", "drums", "kick"]
    assert typed_tags(" , ; ") == []


def test_default_name():
    assert default_name(Path("/x/scatch-1.flac"), 73.9) == "scatch-1-1m13s"


def test_suggests_the_tags_of_the_samples_already_saved(save, folder, make_file):
    save("a", ["drums", "dusty"])
    save("b", ["dusty"])
    make_file("library/all/other.flac")  # not made by scarve
    (folder / "broken.flac").write_text("not sound")
    known = KnownTags(folder.parent)
    known._thread.join()
    assert known.suggest("", []) == ["dusty", "drums"]  # most used first
    assert known.suggest(" D", []) == ["dusty", "drums"]
    assert known.suggest("dr", []) == ["drums"]
    assert known.suggest("drums", []) == []
    assert known.suggest("d", ["dusty"]) == ["drums"]  # not twice
    assert known.has(" Drums ") and not known.has("drum")
    known.add(["dry"])
    assert known.suggest("dr", []) == ["drums", "dry"]


# ---- a folder of links for each tag ---------------------------------------

def test_each_tag_has_a_folder_that_links_to_the_sample(save, library_):
    saver = save("Dusty Break", ["drums", "lo fi", "all", "..."])
    assert saver.linked
    assert names(library_) == ["all", "drums", "lo-fi"]
    for tag in ("drums", "lo-fi"):
        link = library_ / tag / "Dusty-Break.flac"
        assert str(link.readlink()) == "../all/Dusty-Break.flac"
        assert sf.read(link)[0].shape == (49000, 2)
    moved = library_.rename(library_.with_name("moved"))  # the links still work
    assert (moved / "drums" / "Dusty-Break.flac").exists()


def test_a_disk_without_links_still_gets_the_sample(save, folder, monkeypatch):
    def refuse(self, target):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(Path, "symlink_to", refuse)
    (folder.parent / "loops").mkdir()
    (folder.parent / "loops" / "mine.txt").touch()
    saver = save("kick", ["drums"])
    assert names(folder.parent) == ["all", "loops"]  # no empty "drums"
    save("kick", ["loops"])
    assert names(folder.parent / "loops") == ["mine.txt"]
    assert saver.path == folder / "kick.flac" and saver.path.exists()
    assert saver.error is None and not saver.linked


def test_a_file_where_the_tag_folder_should_be_is_left_alone(save, library_):
    (library_ / "drums").write_text("precious")
    saver = save("kick", ["drums", "loud"])
    assert saver.path and saver.linked and saver.blocked == ["drums"]
    assert (library_ / "drums").read_text() == "precious"
    assert names(library_ / "loud") == ["kick.flac"]  # the other tags have theirs


def test_links_are_repaired_at_start(save, folder, library_):
    save("kick", ["drums"])
    save("snare", ["drums", "loud"])
    (folder / "kick.flac").rename(folder / "boom.flac")  # renamed by hand
    (folder / "snare.flac").unlink()                     # deleted by hand
    KnownTags(library_)._thread.join()
    assert names(library_) == ["all", "drums"]  # no empty "loud"
    assert names(library_ / "drums") == ["boom.flac"]


def test_a_new_sample_does_not_inherit_the_links_of_a_deleted_one(save, folder, library_):
    save("kick", ["drums", "loud"])
    (folder / "kick.flac").unlink()  # by hand, while scarve is open
    save("kick", ["bass", "loud"])
    assert names(library_) == ["all", "bass", "loud"]  # "drums" is empty: gone


def test_links_follow_the_tags_written_in_the_sample(save, library_):
    save("kick", ["drums"])
    save("snare", ["drums"])
    wrong = library_ / "bass"
    wrong.mkdir()
    (wrong / "kick.flac").symlink_to("../all/kick.flac")  # a tag it doesn't have
    (wrong / "snare.flac").write_text("precious")         # a real file
    (wrong / "mine.flac").symlink_to("../all/kick.flac")  # a name we never give
    (library_ / "percussion").symlink_to("drums")         # another way into "drums"
    KnownTags(library_)._thread.join()
    assert names(wrong) == ["mine.flac", "snare.flac"]
    assert names(library_ / "drums") == ["kick.flac", "snare.flac"]


def test_links_of_a_file_that_is_not_ours_are_left_alone(library_, make_file):
    make_file("library/all/other.flac")
    (library_ / "drums").mkdir()
    (library_ / "drums" / "other.flac").symlink_to("../all/other.flac")
    KnownTags(library_)._thread.join()
    assert names(library_ / "drums") == ["other.flac"]


def test_only_our_own_dead_links_are_removed(library_, tmp_path):
    mine = library_ / "mine"
    mine.mkdir()
    (mine / "real.flac").touch()
    (mine / "elsewhere.flac").symlink_to("/not/there.flac")
    (mine / "dead.flac").symlink_to("../all/gone.flac")
    remove_dead_links(library_)
    assert names(mine) == ["elsewhere.flac", "real.flac"]


# ---- when saving goes wrong ------------------------------------------------

def test_a_file_cut_by_a_full_disk_is_noticed(save, folder, monkeypatch):
    write = Saver._write

    def cut(self, path):
        write(self, path)
        os.truncate(path, path.stat().st_size // 2)
    monkeypatch.setattr(Saver, "_write", cut)
    saver = save()
    assert saver.path is None and "couldn't be written" in saver.error
    assert names(folder) == []

    def fill(self, path):
        cut(self, path)
        monkeypatch.setattr(library.shutil, "disk_usage",
                            lambda path: type("Usage", (), {"free": 0})())
    monkeypatch.setattr(Saver, "_write", fill)
    assert "enough free space" in save().error


def test_a_folder_that_is_gone_or_read_only_is_explained(save, folder, monkeypatch):
    folder.rmdir()
    assert "doesn't exist any more" in save().error
    folder.mkdir()

    def refuse(self, path):
        raise OSError(errno.EROFS, "Read-only file system")
    monkeypatch.setattr(Saver, "_write", refuse)
    assert "isn't allowed to write" in save().error
    assert names(folder) == []


def test_an_unexpected_error_is_told(save, folder, monkeypatch):
    def fail(self, path):
        raise ValueError("a surprise")
    monkeypatch.setattr(Saver, "_write", fail)
    saver = save()
    assert saver.path is None and "couldn't be written" in saver.error
    assert "a surprise" in saver.detail
    assert names(folder) == []


def test_an_unexpected_error_with_the_links_still_counts_as_saved(save, folder, monkeypatch):
    def fail(*args):
        raise ValueError("a surprise")
    monkeypatch.setattr(library, "link", fail)
    saver = save()
    assert saver.path == folder / "kick.flac" and saver.path.exists()
    assert saver.error is None and not saver.linked


def test_a_recording_with_a_badly_encoded_name(save, make_file):
    path = make_file()
    path = path.rename(path.with_name("caf\udce9.flac"))  # "café" from an old computer
    saver = save(default_name(path, 0), ["drums"], path=path)
    assert saver.error is None and saver.path.name == "caf--0m00s.flac"
    with sf.SoundFile(saver.path) as file:
        assert file.comment.startswith("From caf?.flac, ")


def test_a_badly_encoded_name_in_the_library_does_not_stop_the_others(save, folder, library_):
    for name in ("a", "b", "c"):
        save(name, ["drums"])
    (library_ / "drums" / "c.flac").unlink()
    (folder / "b.flac").rename(folder / "caf\udce9.flac")
    KnownTags(library_)._thread.join()
    assert names(library_ / "drums") == ["a.flac", "c.flac", "caf\udce9.flac"]


def test_a_name_taken_for_nothing_is_given_back(save, folder, monkeypatch):
    def fail(self, target):
        raise OSError(errno.EIO, "Input/output error")
    monkeypatch.setattr(Path, "replace", fail)
    assert save().error
    assert names(folder) == []


def test_cancelling_leaves_nothing(make_file, folder, monkeypatch):
    recording = Recording(make_file())
    recording.scan()
    sound = Prepared(recording, 0, 50000)
    monkeypatch.setattr(Saver, "_check", lambda self, path: self._cancelled.wait(5))
    saver = Saver(sound, folder.parent, "kick", ["drums"])
    saver.cancel()
    assert saver.finished and saver.path is None and saver.error is None
    assert names(folder) == [] and names(folder.parent) == ["all"]
    sound.close()


def test_leftovers_of_a_killed_scarve_are_removed(folder):
    for name in (f".scarve-{os.getpid()}.flac", ".scarve-99999999.flac", "kick.flac"):
        (folder / name).touch()
    remove_leftovers(folder.parent)
    assert names(folder) == [f".scarve-{os.getpid()}.flac", "kick.flac"]
