"""The `scarve` command. For now it only knows --version and --help."""

import argparse
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="scarve",
        description="Carve tagged samples out of audio recordings, from the keyboard.",
        epilog="Early days: opening a recording isn't possible yet.")
    p.add_argument("--version", action="version", version=f"scarve {__version__}")
    p.parse_args(argv)  # --version, --help and unknown options exit here
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
