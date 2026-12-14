"""Make ``rva_calendar_core`` importable. Import this before anything from the core."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_PACKAGE = "rva_calendar_core"


def _sibling_checkouts():
    yield _SCRIPTS.parents[1] / "rva-arts-hub"
    # A linked worktree is not next to the hub; its primary checkout is.
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"], cwd=_SCRIPTS,
            capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return
    yield (_SCRIPTS / common).resolve().parent.parent / "rva-arts-hub"


def _locate() -> None:
    override = os.environ.get("RVA_CALENDAR_CORE_PATH")
    if override:
        if (Path(override) / _PACKAGE).is_dir():
            sys.path.insert(0, str(Path(override).resolve()))
            return
        sys.exit(f"ERROR: RVA_CALENDAR_CORE_PATH={override!r} has no {_PACKAGE} package")
    if importlib.util.find_spec(_PACKAGE):
        return
    for root in _sibling_checkouts():
        if (root / _PACKAGE).is_dir():
            sys.path.insert(0, str(root))
            return
    sys.exit(
        f"ERROR: {_PACKAGE} not found. Clone seanperkins/rva-arts-hub next to this "
        "repository or set RVA_CALENDAR_CORE_PATH to its checkout.")


_locate()
