"""PINKY_WIP Alpha 0.2: assemble the Windows x64 test ZIP from an allowlist (local only, never published here).

    python -B build_alpha02_dist.py      # needs build_alpha.py output and PyInstaller in out/pkgvenv

Contents: the Alpha driver (built by build_alpha.py from Baseline), the screen frozen by PyInstaller (onedir, no Python
needed), the setup script and launchers, README / limits / feedback form, licence texts and SHA256SUMS.txt. Settings,
backups, logs, work paths, tests and test executables are never copied. Every text file is scanned for local paths.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
NAME = "RoyPinkyAssist-Alpha-0.2-win-x64"
OUT = ROOT / "out" / "alpha02_dist"
STAGE = OUT / NAME
DRIVER = ROOT / "out" / "alpha_build" / "roy_finger_smoother"
DLL_SHA = "9114F23B3BB4392DE62583E39A3A68130F5E86AA45895EF4C035FBF862C21826"   # unchanged since Alpha 0.1
VENV = ROOT / "out" / "pkgvenv" / "Scripts" / "python.exe"
DIST = ROOT / "alpha" / "package"
APP_MODULES = ["alpha_gui.py"]                 # PyInstaller follows the imports (session, calib, settings, ipc, core)
USER = (os.environ.get("USERNAME") or Path.home().name).lower()      # the builder's own account name, never written
FORBIDDEN = [re.compile(p, re.I) for p in (r"c:\\users\\", r"c:/users/", r"\\appdata\\local\\temp", re.escape(USER),
                                            r"pinky-lab")]
TEXT = {".txt", ".md", ".cmd", ".ps1", ".json", ".vrdrivermanifest"}
PY_NOTICE = """
## Python (embedded in app\\RoyPinkyAlpha by PyInstaller)
Python 3.12, Copyright (c) 2001 Python Software Foundation. All rights reserved.
Licensed under the PSF License Agreement: https://docs.python.org/3/license.html

## Tcl/Tk (tkinter)
Copyright (c) the Regents of the University of California, Sun Microsystems, Inc., Scriptics Corporation,
ActiveState Corporation and other parties. BSD-style licence: https://www.tcl.tk/software/tcltk/license.html

## PyInstaller bootloader
Copyright (c) 2010-2026, PyInstaller Development Team. GPL 2.0 or later with the PyInstaller bootloader exception,
which allows distributing the bundled application under any licence: https://pyinstaller.org/en/stable/license.html
"""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def freeze():
    work, dist = OUT / "pyi_work", OUT / "pyi_dist"
    for p in (work, dist):
        shutil.rmtree(p, ignore_errors=True)
    subprocess.run([VENV, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "RoyPinkyAlpha",
                    "--add-data", f"{ROOT / 'alpha' / 'standard_v1.json'}{os.pathsep}alpha",
                    "--exclude-module", "numpy", "--exclude-module", "assist_store",
                    "--workpath", work, "--distpath", dist, "--specpath", work, *APP_MODULES],
                   cwd=ROOT, check=True)
    return dist / "RoyPinkyAlpha"


def put(src, rel, data=None):
    dest = STAGE / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if data is not None:
        dest.write_bytes(data)
    else:
        shutil.copyfile(src, dest)
    return dest


def main():
    dll = DRIVER / "bin" / "win64" / "driver_roy_finger_smoother.dll"
    if sha(dll) != os.environ.get("ROY_REVIEWED_SHA256", DLL_SHA).upper():
        raise SystemExit(f"driver DLL differs from the reviewed build: {sha(dll)}")
    app = freeze()
    shutil.rmtree(STAGE, ignore_errors=True)
    put(DRIVER / "driver.vrdrivermanifest", "driver/roy_finger_smoother/driver.vrdrivermanifest")
    put(dll, "driver/roy_finger_smoother/bin/win64/driver_roy_finger_smoother.dll")
    put(None, "driver/roy_finger_smoother/PINKY_ALPHA_DRIVER.txt",
        "PINKY_WIP Roy ring / pinky assist Alpha 0.2 test driver. Marker used by tools\\alpha_setup.ps1.\r\n".encode())
    for f in sorted(app.rglob("*")):
        if f.is_file():
            put(f, Path("app/RoyPinkyAlpha") / f.relative_to(app))
    ps1 = (DIST / "tools" / "alpha_setup.ps1").read_text(encoding="utf8").replace("\r\n", "\n").replace("\n", "\r\n")
    put(None, "tools/alpha_setup.ps1", b"\xef\xbb\xbf" + ps1.encode("utf8"))     # BOM: Windows PowerShell 5.1
    for name in ("1_Install_Alpha.cmd", "2_Start_Alpha.cmd", "3_Restore_Normal.cmd", "Check_Status.cmd"):
        put(DIST / name, name)
    for name in ("README_ja.txt", "FEEDBACK_FORM_ja.txt"):
        text = (DIST / name).read_text(encoding="utf8").replace("\r\n", "\n").replace("\n", "\r\n")
        put(None, name, b"\xef\xbb\xbf" + text.encode("utf8"))
    put(REPO / "LICENSE", "LICENSE.txt")
    notices = (REPO / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf8") + PY_NOTICE
    put(None, "THIRD_PARTY_NOTICES.txt", notices.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf8"))
    problems = []
    for f in STAGE.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            if f.suffix.lower() in TEXT:
                text = data.decode("utf8", "replace")
                problems += [f"{f.relative_to(STAGE)}: {p.pattern}" for p in FORBIDDEN if p.search(text)]
            else:
                low = data.lower()
                problems += [f"{f.relative_to(STAGE)}: {s}" for s in (USER.encode(), str(REPO).lower().encode(),
                                                                      b"pinky-lab")
                             if s in low]
            if f.suffix.lower() in (".pdb", ".log") or f.name.endswith((".bak", ".tmp")):
                problems.append(f"{f.relative_to(STAGE)}: excluded type")
    if problems:
        raise SystemExit("refusing to package:\n  " + "\n  ".join(problems))
    lines = [f"{sha(f)}  {f.relative_to(STAGE).as_posix()}" for f in sorted(STAGE.rglob("*")) if f.is_file()]
    put(None, "SHA256SUMS.txt", ("\r\n".join(lines) + "\r\n").encode("ascii"))
    zpath = OUT / (NAME + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(STAGE.rglob("*")):
            if f.is_file():
                z.write(f, (Path(NAME) / f.relative_to(STAGE)).as_posix())
    digest = sha(zpath)
    (OUT / (NAME + ".zip.sha256")).write_text(f"{digest}  {zpath.name}\n", encoding="ascii")
    n = sum(1 for f in STAGE.rglob("*") if f.is_file())
    print(f"{zpath.name}  {zpath.stat().st_size / 1e6:.1f} MB  {n} files  SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
