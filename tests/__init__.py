"""Every temporary folder of one run lies in one folder, which goes when the run ends."""
import atexit
import os
import re
import shutil
import tempfile
from pathlib import Path

_TOP = Path(tempfile.gettempdir())


def screens(name):
    """Where a check puts its pictures when nobody says where. Kept to be looked at; the next run writes over them."""
    out = _TOP / f"itoc-screens-{os.getuid()}" / name
    out.mkdir(parents=True, exist_ok=True)
    return out


def _sweep():
    """A run that was killed could not clean up; its folder goes when its process is gone."""
    for d in _TOP.glob("itoc-run-*"):
        m = re.fullmatch(r"itoc-run-(\d+)-\w+", d.name)
        if m and not Path("/proc", m[1]).exists() and d.lstat().st_uid == os.getuid() and not d.is_symlink():
            shutil.rmtree(d, ignore_errors=True)


def _gone(folder, pid):
    if os.getpid() == pid:                  # not from a forked child
        shutil.rmtree(folder, ignore_errors=True)


_sweep()
tempfile.tempdir = tempfile.mkdtemp(prefix=f"itoc-run-{os.getpid()}-", dir=_TOP)
atexit.register(_gone, tempfile.tempdir, os.getpid())
