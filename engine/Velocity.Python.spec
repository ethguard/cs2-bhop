from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ['original_entry.py'], pathex=[SPECPATH],
    binaries=[('Velocity.Collision.dll', '.')],
    datas=[('assets', 'assets')],
    hiddenimports=collect_submodules('pymem'),
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['PIL', 'numpy', 'pytest', 'jumpbug', 'automatic_jumpbug'], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='Velocity-Python', debug=False, bootloader_ignore_signals=False,
    strip=False, upx=True, console=False,
    version='velocity_version.txt', disable_windowed_traceback=False,
)
