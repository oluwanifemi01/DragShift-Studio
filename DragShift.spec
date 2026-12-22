# PyInstaller spec. ONEFILE=1 -> portable single exe; otherwise a folder for the installer.
import os
import re
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

onefile = os.environ.get("ONEFILE") == "1"
# the one place the version is written; every build reads it from here
VERSION = re.search(r'__version__ = "([\d.]+)"', Path("dragshift/__init__.py").read_text(encoding="utf-8"))[1]


def windows_version_file():
    """Fill the version into the .exe's Properties → Details template."""
    text = Path("installer/version_info.txt").read_text(encoding="utf-8")
    parts = (VERSION.split(".") + ["0"] * 4)[:4]
    out = Path("build") / "version_info.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text.replace("@TUPLE@", ", ".join(parts)).replace("@VERSION@", VERSION), encoding="utf-8")
    return str(out.resolve())


heif_datas, heif_bins, heif_hidden = collect_all("pillow_heif")

# ffmpeg for video: imageio-ffmpeg ships one static binary per platform. Collect it as a
# binary (not data) so it stays executable and the Mac signing step signs it.
import glob
import imageio_ffmpeg
_ff_dir = os.path.join(os.path.dirname(imageio_ffmpeg.__file__), "binaries")
ffmpeg_bins = [(f, "imageio_ffmpeg/binaries") for f in glob.glob(os.path.join(_ff_dir, "ffmpeg*"))]

a = Analysis(
    ["run.py"],
    datas=[("dragshift/assets", "dragshift/assets"), ("LICENSE", "licenses"),
           ("LICENSE-MIT", "licenses"), ("THIRD_PARTY.md", "licenses")] + heif_datas,
    binaries=heif_bins + ffmpeg_bins,
    hiddenimports=["win32com.client", "PySide6.QtNetwork", "AppKit", "Quartz", "objc", "imageio_ffmpeg", "fontTools.ttLib.tables.C_F_F_",
                   "fontTools.ttLib.tables._c_m_a_p", "fontTools.fontBuilder", "fontTools.misc.eexec"] + heif_hidden,
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtPdf", "pandas", "yaml", "PySide6.QtSql", "PySide6.QtTest",
              "PySide6.QtOpenGL", "PySide6.QtSvgWidgets", "PySide6.QtDesigner", "matplotlib", "scipy"],
)

DROP = ("Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6WebEngine", "Qt63D", "Qt6Multimedia", "Qt6Charts",
        "Qt6VirtualKeyboard", "Qt6Designer", "Qt6ShaderTools", "Qt6Sql", "Qt6Test", "opengl32sw",
        "Qt6OpenGL", "Qt6DataVisualization", "Qt6Positioning", "Qt6Sensors", "Qt6SerialPort",
        "Qt6Bluetooth", "Qt6Nfc", "Qt6RemoteObjects", "Qt6Scxml", "Qt6SpatialAudio", "Qt6TextToSpeech",
        "Qt6WebChannel", "Qt6WebSockets", "Qt6Svg", "qtquick", "qml",
        "libgtk-3", "libgdk-3", "libqgtk3", "libatk-")
a.binaries = [b for b in a.binaries if not any(d.lower() in b[0].lower() for d in DROP)]
a.datas = [d for d in a.datas if "translations" not in d[0].replace("\\", "/")]

pyz = PYZ(a.pure)
import sys
IS_MAC = sys.platform == "darwin"
common = dict(name="DragShift", console=False, upx=False)
IS_LINUX = sys.platform.startswith("linux")
if IS_MAC:
    common.update(icon="dragshift/assets/dragshift.icns")
elif IS_LINUX:
    common.update(name="dragshift")       # icon comes from the .desktop file / hicolor theme
else:
    common.update(icon="dragshift/assets/dragshift.ico", version=windows_version_file())

if IS_MAC:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, argv_emulation=False, **common)
    coll = COLLECT(exe, a.binaries, a.datas, name="DragShift", upx=False)
    app = BUNDLE(
        coll,
        name="DragShift.app",
        icon="dragshift/assets/dragshift.icns",
        bundle_identifier="com.dragshift.app",
        info_plist={
            "CFBundleName": "DragShift",
            "CFBundleDisplayName": "DragShift",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSUIElement": True,                 # menu-bar app, no Dock icon
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            # show up in Finder's "Open With" for any file, and accept drops on the app icon
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Any file",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["public.item", "public.content", "public.data"],
            }],
        },
    )
elif IS_LINUX:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, name="dragshift", upx=False)  # no strip: breaks OpenBLAS with Debian 12 binutils
elif onefile:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, name="DragShift", upx=False)
