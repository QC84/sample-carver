import pytest

from scarve import __version__, cli


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"scarve {__version__}\n"


def test_no_arguments_shows_help(capsys):
    assert cli.main([]) == 0
    assert "usage: scarve" in capsys.readouterr().out


def test_unknown_option_is_refused(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--nope"])
    assert exit_info.value.code == 2
    assert "--nope" in capsys.readouterr().err


def test_missing_file_is_explained(tmp_path, capsys):
    assert cli.main([str(tmp_path / "nope.flac")]) == 1
    assert "doesn't exist" in capsys.readouterr().err


def test_no_desktop_is_explained(make_file, monkeypatch, capsys):
    for name in ("QT_QPA_PLATFORM", "WAYLAND_DISPLAY", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main([str(make_file())]) == 1
    assert "from your desktop" in capsys.readouterr().err


def test_missing_x11_package_is_named(monkeypatch):
    def missing(name):
        raise OSError
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(cli.ctypes, "CDLL", missing)
    assert "sudo apt install libxcb-cursor0" in cli.screen_problem()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert cli.screen_problem() is None
