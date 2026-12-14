# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [('models', 'models'), ('web', 'web'), ('assets/bongoparty.ico', 'assets')]
datas += collect_data_files('certifi')
binaries = [('party_worker.exe', '.'), ('sprite_worker.exe', '.')]
hiddenimports = ['render', 'internet_room', 'pet_layers', 'pygame._sdl2.controller']
hiddenimports += collect_submodules('OpenGL.platform')
tmp_ret = collect_all('live2d')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['windowed_io.py'],
    excludes=['matplotlib', 'scipy', 'pytest', 'IPython', 'cv2'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='BongoParty',
    icon='assets/bongoparty.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    uac_admin=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='BongoParty',
)



