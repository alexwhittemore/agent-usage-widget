# PyInstaller build recipe: run build.bat (or `python -m PyInstaller ClaudeUsageMeter.spec`).
# Produces a single windowed dist/ClaudeUsageMeter.exe with the icon bundled inside.
import os

here = os.path.abspath(SPECPATH)

a = Analysis(
    [os.path.join(here, "claude_usage_widget.py")],
    pathex=[here],
    datas=[(os.path.join(here, "icon.ico"), ".")],
    excludes=["PIL", "numpy", "PyInstaller"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="ClaudeUsageMeter",
    icon=os.path.join(here, "icon.ico"),
    console=False,
    upx=False,
)
