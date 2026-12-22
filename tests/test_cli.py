import pytest

from scarve import __version__, cli

DIR = ["--dir", "library"]  # in the test's own folder, see in_a_temporary_folder


@pytest.fixture(autouse=True)
def in_a_temporary_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "library").mkdir()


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
    assert cli.main([str(tmp_path / "nope.flac"), *DIR]) == 1
    assert "doesn't exist" in capsys.readouterr().err


def test_no_desktop_is_explained(make_file, monkeypatch, capsys):
    for name in ("QT_QPA_PLATFORM", "WAYLAND_DISPLAY", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main([str(make_file()), *DIR]) == 1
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


@pytest.fixture
def shown(monkeypatch):
    """Pretend to be in a terminal, and record whether the window would open."""
    opened = []
    monkeypatch.setattr(cli, "show", lambda recording, folder: opened.append(folder) or 0)
    monkeypatch.setattr(cli.sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    return opened


@pytest.mark.parametrize("answer, opens", [("", True), ("y", True), ("YES", True),
                                           ("n", False), ("what", False)])
def test_asks_before_opening(make_file, shown, monkeypatch, capsys, answer, opens):
    monkeypatch.setattr("builtins.input", lambda question: answer)
    assert cli.main([str(make_file()), *DIR]) == (0 if opens else 1)
    assert bool(shown) == opens
    out = capsys.readouterr().out
    assert "about 100 MB of RAM" in out and "CPU" in out and "Disk: about 16 MB" in out


@pytest.mark.parametrize("key", [EOFError, KeyboardInterrupt])
def test_ctrl_c_or_ctrl_d_at_the_question_means_no(make_file, shown, monkeypatch, key):
    def pressed(question):
        raise key
    monkeypatch.setattr("builtins.input", pressed)
    assert cli.main([str(make_file()), *DIR]) == 1
    assert not shown


def test_y_skips_the_question_but_still_informs(make_file, shown, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda question: pytest.fail("it asked"))
    assert cli.main(["-y", str(make_file()), *DIR]) == 0
    assert shown
    assert "of RAM" in capsys.readouterr().out


def test_no_terminal_to_answer_in(make_file, shown, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "stdin", type("Pipe", (), {"isatty": lambda self: False})())
    assert cli.main([str(make_file()), *DIR]) == 1
    assert not shown
    assert "add -y" in capsys.readouterr().out


def test_dir_is_required(make_file, capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main([str(make_file())])
    assert exit_info.value.code == 2
    assert "--dir ~/Samples/library" in capsys.readouterr().err


def test_asks_before_creating_the_folder_even_with_y(make_file, shown, monkeypatch, tmp_path,
                                                     capsys):
    new, questions = tmp_path / "a" / "b", []
    monkeypatch.setattr("builtins.input", lambda question: questions.append(question) or "n")
    assert cli.main(["-y", str(make_file()), "--dir", str(new)]) == 1
    assert questions == ["Create it? [Y/n] "]
    assert f"doesn't exist yet: {new}" in capsys.readouterr().out
    assert not new.parent.exists() and not shown
    monkeypatch.setattr("builtins.input", lambda question: "")
    assert cli.main(["-y", str(make_file()), "--dir", str(new)]) == 0
    assert shown == [new] and (new / "all").is_dir()
    assert "Folder created" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda question: pytest.fail("it asked again"))
    assert cli.main(["-y", str(make_file()), "--dir", str(new)]) == 0
    assert "created" not in capsys.readouterr().out


def test_the_folder_is_only_created_once_everything_is_confirmed(make_file, shown, monkeypatch,
                                                                 tmp_path):
    answers = iter(["y", "n"])  # the folder, then the CPU and RAM
    monkeypatch.setattr("builtins.input", lambda question: next(answers))
    assert cli.main([str(make_file()), "--dir", str(tmp_path / "new")]) == 1
    assert not (tmp_path / "new").exists() and not shown


def test_no_terminal_to_ask_about_the_folder(make_file, shown, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.sys, "stdin", type("Pipe", (), {"isatty": lambda self: False})())
    assert cli.main(["-y", str(make_file()), "--dir", str(tmp_path / "new")]) == 1
    assert "create the folder first" in capsys.readouterr().out
    assert not (tmp_path / "new").exists()


def test_a_folder_that_cannot_be_used_is_refused(make_file, shown, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda question: "y")
    file = make_file()
    assert cli.main(["-y", str(file), "--dir", str(file)]) == 1
    assert "isn't a folder" in capsys.readouterr().err
    assert cli.main(["-y", str(file), "--dir", str(file / "x")]) == 1
    assert "can't be used" in capsys.readouterr().err
    monkeypatch.setattr(cli.os, "access", lambda path, mode: False)
    assert cli.main(["-y", str(file), "--dir", str(tmp_path)]) == 1
    assert "isn't allowed to write" in capsys.readouterr().err
    assert not shown


def test_says_that_it_is_running(make_file, tmp_path, monkeypatch, capsys):
    from PySide6.QtWidgets import QApplication

    from scarve.recording import Recording
    monkeypatch.setattr(QApplication, "exec", lambda *args: QApplication.closeAllWindows())
    monkeypatch.setattr(cli.signal, "signal", lambda *args: None)
    assert cli.show(Recording(make_file()), tmp_path / "library") == 0
    assert "scarve is running... (Ctrl+Q in its window to quit)" in capsys.readouterr().out


def test_only_the_portal_warning_is_hidden():
    # Found on KDE: "Failed to register with host portal ... App info not found".
    from PySide6.QtCore import QLoggingCategory, QtMsgType
    cli.hide_portal_warning()
    assert not QLoggingCategory("qt.qpa.services").isEnabled(QtMsgType.QtWarningMsg)
    assert QLoggingCategory("qt.qpa.xcb").isEnabled(QtMsgType.QtWarningMsg)
