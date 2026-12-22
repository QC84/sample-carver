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
