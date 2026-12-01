# -*- mode: python ; coding: utf-8 -*-
# Build:  py -m PyInstaller sitecore_switcher.spec --noconfirm
# uac_admin embeds a manifest so Windows asks for elevation on launch (needed for IIS + services).

a = Analysis(
    ['sitecore_switcher.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['pystray._win32', 'PIL._tkinter_finder'],
    hookspath=[],
    runtime_hooks=[],
    excludes=['numpy', 'matplotlib'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SitecoreSwitcher',
    icon='assets/icon.ico',
    console=False,
    uac_admin=True,
    upx=False,
    debug=False,
    strip=False,
    runtime_tmpdir=None,
)
