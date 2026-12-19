import argparse
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

parser = argparse.ArgumentParser()
parser.add_argument("--onedir", action="store_true")
onedir = parser.parse_args().onedir

root = Path(SPECPATH).parent
name = "CTREChaosVoting"
overlay = Path("chaos_voting/overlay")
assets = [overlay / file for file in ("overlay.html", "overlay.css", "overlay.js", "fonts.js")]
analysis = Analysis(
    [str(root / "chaos_voting/ui/__main__.py")],
    pathex=[str(root)],
    datas=[(str(root / asset), str(overlay)) for asset in assets],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    [] if onedir else analysis.binaries,
    [] if onedir else analysis.datas,
    exclude_binaries=onedir,
    name=name,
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
