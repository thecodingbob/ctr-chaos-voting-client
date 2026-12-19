import argparse
import runpy
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.utils.win32 import versioninfo as win

parser = argparse.ArgumentParser()
parser.add_argument("--onedir", action="store_true")
onedir = parser.parse_args().onedir

root = Path(SPECPATH).parent
name = "CTREChaosVoting"
icon = root / "chaos_voting/ui/chaos.ico"
version = runpy.run_path(str(root / "chaos_voting/__init__.py"))["__version__"]
file_version = (*map(int, version.split(".")), 0)
properties = {
    "FileDescription": "Chaos voting client for Crash Team Racing Expanded",
    "FileVersion": version,
    "InternalName": name,
    "OriginalFilename": f"{name}.exe",
    "ProductName": "CTRE Chaos Voting",
    "ProductVersion": version,
}
# US English, Unicode
strings = win.StringTable("040904B0", [win.StringStruct(k, v) for k, v in properties.items()])
metadata = win.VSVersionInfo(
    ffi=win.FixedFileInfo(filevers=file_version, prodvers=file_version),
    kids=[
        win.StringFileInfo([strings]),
        win.VarFileInfo([win.VarStruct("Translation", [0x0409, 1200])]),
    ],
)
overlay = Path("chaos_voting/overlay")
assets = [overlay / file for file in ("overlay.html", "overlay.css", "overlay.js", "fonts.js")]
analysis = Analysis(
    [str(root / "chaos_voting/ui/__main__.py")],
    pathex=[str(root)],
    datas=[(str(root / asset), str(overlay)) for asset in assets] + [(str(icon), "chaos_voting/ui")],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    [] if onedir else analysis.binaries,
    [] if onedir else analysis.datas,
    exclude_binaries=onedir,
    name=name,
    icon=str(icon),
    version=metadata,
    console=False,
    upx=False,
)
if onedir:
    COLLECT(exe, analysis.binaries, analysis.datas, name=name, upx=False)
else:
    archive = CArchiveReader(exe.name)

for asset in assets:
    data = (Path(DISTPATH) / name / "_internal" / asset).read_bytes() if onedir else archive.extract(str(asset))
    if data != (root / asset).read_bytes():
        raise ValueError(f"Incorrect overlay asset in build: {asset}")
