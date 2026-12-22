"""The `scarve` command: checks the file, then opens the window."""

import argparse
import ctypes
import os
import signal
import sys
from pathlib import Path

from . import __version__


def screen_problem() -> str | None:
    """Why a window can't open here, or None. Qt itself would just crash."""
    if os.environ.get("QT_QPA_PLATFORM"):  # someone chose; the tests do
        return None
    if os.environ.get("WAYLAND_DISPLAY"):
        return None
    if not os.environ.get("DISPLAY"):
        return "scarve opens a window, so it must be started from your desktop."
    try:
        ctypes.CDLL("libxcb-cursor.so.0")  # Qt needs it on X11 only
    except OSError:
        return ("scarve needs one more package to open a window on X11:\n"
                "sudo apt install libxcb-cursor0")
    return None


def ask(question: str, no_terminal: str) -> bool:
    """A yes/no question, where Enter means yes."""
    if not sys.stdin.isatty():
        # No one can answer (e.g. started from a script): refuse, don't hang.
        print(no_terminal)
        return False
    try:
        answer = input(f"{question} [Y/n] ").strip().lower()
    except (EOFError, KeyboardInterrupt):  # Ctrl+D or Ctrl+C: no answer, so no
        print()
        return False
    return answer in ("", "y", "yes")


def confirm_usage(recording, yes: bool) -> bool:
    """Say what scarve will use, and ask whether to go on."""
    from .playback import SAMPLE_BYTES
    from .usage import available_ram, expected_ram, human
    ram = human(expected_ram(recording.expected, recording.channels))
    available = available_ram()
    print(f"scarve will use about {ram} of RAM"
          + (f" ({human(available)} available)." if available else "."))
    print("CPU: almost none while nothing moves, up to one core while reading "
          "the file, moving or zooming.")
    minute = human(60 * recording.rate * recording.channels * SAMPLE_BYTES)
    print(f"Disk: about {minute} per minute of sound you play, freed when you quit.")
    return yes or ask("Continue?", "Not a terminal: add -y to start without the question.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="scarve",
        description="Carve tagged samples out of audio recordings, from the keyboard.",
        epilog="Example: scarve recording.flac --dir ~/Samples/library")
    p.add_argument("file", type=Path, nargs="?", help="the FLAC or WAV recording to open")
    p.add_argument("--dir", type=Path, metavar="FOLDER",
                   help="your library: where to save the samples (required)")
    p.add_argument("-y", "--yes", action="store_true",
                   help="don't ask to confirm the CPU and RAM use")
    p.add_argument("--version", action="version", version=f"scarve {__version__}")
    args = p.parse_args(argv)
    if args.file is None:
        p.print_help()
        return 0
    if args.dir is None:
        p.error("say where to save the samples, for example --dir ~/Samples/library")

    # Imported here so that --version and --help stay instant.
    from .recording import Recording, RecordingError
    try:
        recording = Recording(args.file)
    except RecordingError as exc:
        print(exc, file=sys.stderr)
        return 1
    if problem := screen_problem():
        print(problem, file=sys.stderr)
        return 1
    folder = args.dir.expanduser().absolute()
    if folder.exists() and not folder.is_dir():
        print(f"This isn't a folder: {folder}", file=sys.stderr)
        return 1
    new = not folder.exists()
    if new:  # asked even with -y: it may be a typing mistake
        print(f"This folder doesn't exist yet: {folder}")
        if not ask("Create it?", "Not a terminal: create the folder first."):
            return 1
    else:
        print(f"Samples will be saved in {folder}")
    if not confirm_usage(recording, args.yes):
        return 1
    from .library import ALL, remove_leftovers
    try:
        (folder / ALL).mkdir(parents=True, exist_ok=True)
        remove_leftovers(folder)
    except OSError as exc:
        print(f"This folder can't be used: {folder}\n{exc.strerror}", file=sys.stderr)
        return 1
    if not all(os.access(path, os.W_OK | os.X_OK) for path in (folder, folder / ALL)):
        print(f"scarve isn't allowed to write in this folder: {folder}", file=sys.stderr)
        return 1
    if new:
        print(f"Folder created. Samples will be saved in {folder}")
    return show(recording, folder)


def hide_portal_warning() -> None:
    """Qt introduces scarve to the desktop as "scarve", and the desktop answers
    that it knows no such app, because we don't install a menu entry. That only
    matters for services we don't use, such as taking screenshots, but Qt prints
    a long warning. Its other warnings are still shown.
    """
    from PySide6.QtCore import QLoggingCategory
    QLoggingCategory.setFilterRules("qt.qpa.services.warning=false")


def show(recording, folder: Path) -> int:
    from PySide6.QtWidgets import QApplication

    from .window import Window
    hide_portal_warning()
    # Ctrl+C in the terminal: let the system end scarve at once. Python's own
    # handling would wait until Qt gives it a turn.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication.instance() or QApplication(["scarve"])
    app.setApplicationName("scarve")
    app.setDesktopFileName("scarve")
    window = Window(recording, folder)
    window.show()
    print("scarve is running... (Ctrl+Q in its window to quit)", flush=True)
    app.exec()  # returns once the window is closed
    if window.error:
        print(window.error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
