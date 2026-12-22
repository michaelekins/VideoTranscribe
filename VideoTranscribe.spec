# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller build specification for VideoTranscribe (Windows, macOS, Linux).

Build locally with:
    pyinstaller --clean VideoTranscribe.spec
"""

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

block_cipher = None

datas = []
binaries = []
hiddenimports = []

# Collect native libraries, VAD models, and bundled FFmpeg across platforms
for pkg in (
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "imageio_ffmpeg",
    "av",
    "tokenizers",
):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Bundle default vocabulary.txt if present in the repo
vocab_file = Path("vocabulary.txt")
if vocab_file.exists():
    datas.append((str(vocab_file), "."))

a = Analysis(
    ["gui.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VideoTranscribe",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="VideoTranscribe",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="VideoTranscribe.app",
        icon=None,
        bundle_identifier="com.videotranscribe.app",
        info_plist={
            "CFBundleName": "VideoTranscribe",
            "CFBundleDisplayName": "VideoTranscribe",
            "CFBundleShortVersionString": "1.0.0",
            "NSHighResolutionCapable": True,
        },
    )
