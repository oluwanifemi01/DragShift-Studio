"""DragShift: Shift+drag any file to convert or edit it from a radial liquid-glass menu."""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QDir, QObject, QPointF, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QPainter,
                           QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QSystemTrayIcon, QWidget

from . import __version__, convert, glass, imaging, report, theme, tools, tools_video, video
from .radial import Item, RadialMenu
from .settings import Settings, SettingsWindow, WelcomeWindow, TRIGGERS
from .toasts import ToastStack
from . import audio, tools_audio
from . import tools_video_edit, video_edit
from . import pdf_redact, pdf_text
from .tools_pdf import SplitWindow
from .tools_pdf_edit import PdfEditWindow
from .tools_pdf_redact import PdfRedactWindow, UnlockWindow
from .trigger import DragShiftWatcher
from .util import UserError, category, file_size, human_size, keep, release

APP_NAME = "DragShift"
RELEASES_URL = "https://github.com/oluwanifemi01/DragShift-Studio/releases/latest"
VERSION = __version__
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
from .handoff import ipc_name
IPC_NAME = ipc_name()

GLYPHS = {"Compress": "compress", "Metadata": "info", "Redact": "redact", "Crop": "crop", "Edit": "adjust",      # see icons.py
          "Annotate": "pencil", "Add BG": "backdrop", "Resize": "resize", "Split": "split", "Rotate": "rotate-right",
          "Merge": "merge", "Protect": "lock", "Extract": "extract", "Trim": "scissors", "GIF": "loop", "Mute": "mute",
          "Frame": "camera", "Volume": "volume", "Join": "join", "Unlock": "unlock", "Edit text": "text-cursor"}

HINTS = {
    "Compress": "Shrink file size", "Metadata": "View · remove GPS", "Redact": "Hide private info",
    "Crop": "Trim to a ratio", "Edit": "Light · colour · rotate", "Annotate": "Arrows · text · steps",
    "Add BG": "Gradient backdrop", "Resize": "Change dimensions", "Split": "Pick pages · ranges",
    "Rotate": "Turn pages 90°", "Merge": "Join into one PDF", "Protect": "Add a password",
    "Extract": "Save embedded images", "Unlock": "Remove the password", "Edit text": "Click words and type",
}
FORMAT_HINTS = {"JPG": "Small, universal", "PNG": "Lossless · transparency", "WEBP": "Smallest for web",
                "HEIC": "iPhone format", "TIFF": "Print · archival", "AVIF": "Next-gen, tiny",
                "BMP": "Uncompressed", "PDF": "Document", "ICO": "Windows icon", "GIF": "Legacy web",
                "DOCX": "Editable Word", "TXT": "Plain text"}

VIDEO_HINTS = {"Compress": "Shrink · fit a size limit", "Resize": "1080p · 720p · 480p",
               "Trim": "Cut start and end", "GIF": "Loop a short clip", "Mute": "Remove the sound",
               "Frame": "Save a still image", "Edit": "Rotate · crop · speed · colour",
               "Join": "Combine into one video"}
VIDEO_FORMAT_HINTS = {"MP4": "Plays everywhere", "WEBM": "Open web format", "MOV": "Apple · editing",
                      "GIF": f"Loop · first {video.GIF_MAX_SECONDS} s", "MP3": "Sound only",
                      "M4A": "Sound only · smaller"}

IMAGE_TOOLS = ["Compress", "Resize", "Crop", "Edit", "Annotate", "Redact", "Add BG", "Metadata"]
VIDEO_TOOLS = ["Compress", "Trim", "Edit", "Resize", "GIF", "Mute", "Frame"]
AUDIO_TOOLS = ["Compress", "Trim", "Volume"]
AUDIO_HINTS = {"Compress": "Shrink · fit a size limit", "Trim": "Cut start and end",
               "Volume": "Even out · louder · quieter"}
AUDIO_FORMAT_HINTS = {"MP3": "Plays everywhere", "M4A": "Apple · smaller", "WAV": "Uncompressed",
                      "FLAC": "Lossless, smaller than WAV", "OGG": "Open format"}
PDF_TOOLS = ["Edit text", "Redact", "Compress", "Split", "Rotate", "Protect", "Extract", "Metadata"]
PDF_TOOLS_MANY = ["Merge", "Compress", "Split", "Rotate", "Extract"]     # the others open one file at a time


# ---------------------------------------------------------------- background jobs
class _Sig(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(float)
    cancelled = Signal()


class Job(QRunnable):
    def __init__(self, action: str, srcs: list, fn, extra: str = ""):
        super().__init__()
        self.action, self.srcs, self.fn, self.extra = action, srcs, fn, extra
        self.sig = _Sig()

    def run(self):
        try:
            outs = self.fn() or []
            self.sig.done.emit(report.summarize(self.action, self.srcs, outs, self.extra))
        except video.Cancelled:
            self.sig.cancelled.emit()
        except UserError as e:
            self.sig.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.sig.failed.emit(friendly_error(e))


def friendly_error(e: Exception) -> str:
    msg = str(e) or e.__class__.__name__
    low = msg.lower()
    if isinstance(e, PermissionError) or "permission denied" in low:
        return "No permission to write next to this file. Try a folder you own, or set Settings → Save results → subfolder."
    if "cannot identify image" in low:
        return "This file doesn't look like an image DragShift can read."
    if isinstance(e, FileNotFoundError):
        return "The file was moved or deleted."
    return msg


# ---------------------------------------------------------------- icon
def make_tray_icon() -> QIcon:
    """macOS menu bar wants a monochrome 'template' image; Windows gets the colour icon."""
    if not IS_MAC:
        return make_icon()
    pm = QPixmap(44, 44)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    from PySide6.QtGui import QPen
    p.setPen(QPen(QColor(0, 0, 0), 4.5))
    p.drawEllipse(QPointF(22, 22), 14, 14)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0))
    p.drawEllipse(QPointF(22, 22), 5, 5)
    for a in range(0, 360, 45):  # petal gaps
        import math
        x, y = 22 + 14 * math.cos(math.radians(a + 22.5)), 22 + 14 * math.sin(math.radians(a + 22.5))
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.drawEllipse(QPointF(x, y), 2.2, 2.2)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    p.end()
    pm.setDevicePixelRatio(2.0)
    icon = QIcon(pm)
    icon.setIsMask(True)
    return icon


def make_icon() -> QIcon:
    ico = Path(__file__).with_name("assets") / "dragshift.ico"
    if ico.exists():
        return QIcon(str(ico))
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(glass.iridescent_pen(QPointF(32, 32), 7, 255))
    p.drawEllipse(QPointF(32, 32), 24, 24)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- the app
class DragShiftApp(QObject):
    def __init__(self, qapp: QApplication):
        super().__init__()
        self.qapp = qapp
        self.settings = Settings()
        self.settings.apply()
        self.pool = QThreadPool.globalInstance()
        self.windows: list[QWidget] = []
        self.toasts = ToastStack()
        self.menu = RadialMenu(self.build_rings, self.describe)
        self.menu.activated.connect(self.run_item)
        self.menu.key_name = self.trigger_label().split()[0]

        # the watcher only manages menus it opened (drag mode); click-mode menus (tray, right-click,
        # Send To) must not be closed just because no mouse button is held
        self.watcher = DragShiftWatcher(lambda: self.menu.isVisible() and not self.menu.click_mode,
                                        lambda: self.menu.got_drag, self)
        self.watcher.set_key(self.settings.get("trigger"))
        self.watcher.show_menu.connect(lambda pos: self.menu.popup(pos))
        self.watcher.toggle_ring.connect(self.menu.next_ring)
        self.watcher.hide_menu.connect(self.menu.close_menu)
        self.watcher.start()

        # files handed over by "Send to", the right-click menu, or a second launch
        self._pending: list[str] = []
        self._pending_timer = QTimer(self, singleShot=True, interval=280, timeout=self._flush_pending)
        self.server = QLocalServer(self)
        QLocalServer.removeServer(IPC_NAME)
        self.server.listen(IPC_NAME)
        self.server.newConnection.connect(self._ipc)

        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} — press {self.trigger_label()} while dragging a file")
        m = QMenu()
        m.setStyleSheet(theme.qss())
        self.qapp.styleHints().colorSchemeChanged.connect(lambda *_: m.setStyleSheet(theme.qss()))
        self.act_enabled = QAction("Enabled", m, checkable=True, checked=True)
        self.act_enabled.toggled.connect(lambda on: setattr(self.watcher, "enabled", on))
        m.addAction(self.act_enabled)
        m.addAction("Open a file…", self.open_dialog)
        m.addSeparator()
        m.addAction("Settings…", self.open_settings)
        m.addAction("How to use", self.show_welcome)
        m.addSeparator()
        about = m.addAction(f"{APP_NAME} Studio {VERSION}")
        about.setEnabled(False)
        # only opens the page in the browser: the app itself never goes online
        m.addAction("Check for updates…", lambda: QDesktopServices.openUrl(QUrl(RELEASES_URL)))
        m.addSeparator()
        m.addAction(f"Quit {APP_NAME}", self.qapp.quit)
        self.tray_menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self._tray_click)
        self.tray.show()

    def trigger_label(self) -> str:
        return dict(TRIGGERS).get(self.settings.get("trigger"), "Shift")

    # ------------------------------------------------------------ IPC
    def _ipc(self):
        sock = self.server.nextPendingConnection()
        if sock is None:
            return
        buf = bytearray()
        done = {"v": False}

        def consume():
            if done["v"]:
                return
            try:
                buf.extend(bytes(sock.readAll()))
            except RuntimeError:
                pass
            try:
                data = json.loads(buf.decode("utf-8"))
            except Exception:
                return  # incomplete: wait for more
            done["v"] = True
            files = [f for f in data.get("files", []) if os.path.exists(f)]
            print(f"IPC: {len(files)} file(s) handed over", flush=True)
            if files:
                self.queue_files(files)
            elif data.get("show"):
                self.toasts.info("DragShift is already running",
                                 f"Drag any file and press {self.trigger_label()}. It lives in the tray.")
            sock.disconnectFromServer()
            sock.deleteLater()

        # Windows pipes: the sender may already be gone, so read on every signal + a fallback timer
        sock.readyRead.connect(consume)
        sock.disconnected.connect(consume)
        for ms in (0, 50, 200, 600):
            QTimer.singleShot(ms, consume)

    def queue_files(self, files: list[str]):
        """Explorer's right-click menu launches once per file: gather them, then show one menu."""
        for f in files:
            if f not in self._pending:
                self._pending.append(f)
        self._pending_timer.start()

    def _flush_pending(self):
        files, self._pending = self._pending, []
        if files:
            self.show_click_menu(files)

    # ------------------------------------------------------------ menu contents
    def describe(self, paths: list[str]) -> str:
        if len(paths) > 1:
            return f"{len(paths)} files"
        return human_size(file_size(paths[0]))

    def build_rings(self, paths: list[str]) -> dict[str, list[Item]]:
        cat = category(paths[0])
        if cat is None:
            return {"Unsupported": []}
        if cat == "pdf" and len(paths) == 1 and pdf_redact.is_locked(paths[0]):
            return {"Tools": [Item("Unlock", GLYPHS["Unlock"], key="tool:Unlock", hint=HINTS["Unlock"])]}
        ext = Path(paths[0]).suffix
        same = [p for p in paths if category(p) == cat]
        convert_items = []
        targets = {"video": video.targets_for, "audio": audio.targets_for}.get(
            cat, lambda e: convert.targets_for(cat, e))(ext)
        hints = {"video": VIDEO_FORMAT_HINTS, "audio": AUDIO_FORMAT_HINTS}.get(cat, FORMAT_HINTS)
        for t in targets:
            hint = hints.get(t, "")
            if cat == "image" and t == "PDF" and len(same) > 1:
                hint = f"{len(same)} images → 1 PDF"
            convert_items.append(Item(t, key=f"convert:{t}", hint=hint))
        rings: dict[str, list[Item]] = {"Convert": convert_items}
        if cat == "video":
            names = (["Join"] if len(same) > 1 else []) + VIDEO_TOOLS
            rings["Tools"] = [Item(n, GLYPHS[n], key=f"tool:{n}", hint=VIDEO_HINTS[n]) for n in names]
        elif cat == "audio":
            rings["Tools"] = [Item(n, GLYPHS[n], key=f"tool:{n}", hint=AUDIO_HINTS[n]) for n in AUDIO_TOOLS]
        elif cat == "image":
            rings["Tools"] = [Item(n, GLYPHS[n], key=f"tool:{n}", hint=HINTS[n]) for n in IMAGE_TOOLS]
        elif cat == "pdf":
            names = PDF_TOOLS_MANY if len(same) > 1 else PDF_TOOLS
            rings["Tools"] = [Item(n, GLYPHS[n], key=f"tool:{n}", hint=HINTS[n]) for n in names]
        return rings

    # ------------------------------------------------------------ actions
    def run_item(self, item: Item, paths: list[str]):
        cat = category(paths[0])
        paths = [p for p in paths if category(p) == cat]
        kind, name = item.key.split(":", 1)
        if cat == "video":
            self.run_video(kind, name, paths)
            return
        if cat == "audio":
            self.run_audio(kind, name, paths)
            return
        if kind == "convert":
            if cat == "image" and name == "PDF" and len(paths) > 1:
                self.submit(f"convert:{name}", paths, lambda: convert.images_to_single_pdf(paths),
                            f"Combining {len(paths)} images…")
            else:
                verb = f"Converting to {name}…"
                self.submit(f"convert:{name}", paths,
                            lambda: [o for p in paths for o in convert.convert(p, cat, name)], verb)
            return
        if cat == "pdf":
            if name == "Merge":
                self.submit("tool:Merge", paths, lambda: [imaging.merge_pdfs(paths)], "Merging…")
            elif name == "Metadata":
                self.open_window(tools.MetadataWindow(paths[0], self.notify, is_pdf=True))
            elif name in ("Protect", "Redact", "Unlock", "Edit text") or (name == "Split" and len(paths) == 1):
                window = {"Protect": tools.ProtectWindow, "Redact": PdfRedactWindow, "Unlock": UnlockWindow, "Edit text": PdfEditWindow,
                          "Split": SplitWindow}[name]
                try:
                    self.open_window(window(paths[0], self.notify))
                except UserError as e:
                    self.toasts.error(f"Couldn't open {name}", str(e))
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    self.toasts.error(f"Couldn't open {name}", friendly_error(e))
            else:
                fns = {"Compress": lambda p: [imaging.compress_pdf(p)], "Split": imaging.split_pdf,
                       "Rotate": lambda p: [imaging.rotate_pdf(p)], "Extract": imaging.extract_pdf_images}
                f = fns[name]
                self.submit(f"tool:{name}", paths, lambda: [o for p in paths for o in f(p)],
                            {"Compress": "Compressing…", "Split": "Splitting…", "Rotate": "Rotating…",
                             "Extract": "Extracting images…"}[name])
            return
        windows = {"Crop": tools.CropWindow, "Add BG": tools.AddBgWindow, "Annotate": tools.AnnotateWindow,
                   "Redact": tools.RedactWindow, "Edit": tools.EditWindow, "Metadata": tools.MetadataWindow}
        try:
            if name == "Compress":
                self.open_window(tools.CompressWindow(paths, self.notify))
            elif name == "Resize":
                self.open_window(tools.ResizeWindow(paths, self.notify))
            else:
                self.open_window(windows[name](paths[0], self.notify))
        except UserError as e:
            self.toasts.error(f"Couldn't open {name}", str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.toasts.error(f"Couldn't open {name}", friendly_error(e))

    def run_audio(self, kind: str, name: str, paths: list[str]):
        if kind == "convert":
            self.submit(f"convert:{name}", paths,
                        lambda ctl: video.each(paths, ctl, lambda p, c: audio.convert(p, name, c)),
                        f"Converting to {name}…", cancellable=True)
            return
        windows = {"Compress": tools_audio.AudioCompressWindow, "Volume": tools_audio.AudioVolumeWindow,
                   "Trim": tools_audio.AudioTrimWindow}
        try:
            self.open_window(windows[name](paths[0] if name == "Trim" else paths, self.notify))
        except UserError as e:
            self.toasts.error(f"Couldn't open {name}", str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.toasts.error(f"Couldn't open {name}", friendly_error(e))

    def run_video(self, kind: str, name: str, paths: list[str]):
        if kind == "convert":
            self.submit(f"convert:{name}", paths,
                        lambda ctl: video.each(paths, ctl, lambda p, c: video.convert(p, name, c)),
                        f"Converting to {name}…", cancellable=True)
            return
        if name == "Mute":
            self.submit("tool:Mute", paths, lambda ctl: video.each(paths, ctl, video.mute),
                        "Removing sound…", cancellable=True)
            return
        windows = {"Compress": tools_video.CompressVideoWindow, "Resize": tools_video.ResizeVideoWindow,
                   "Trim": tools_video.TrimWindow, "GIF": tools_video.GifWindow,
                   "Frame": tools_video.FrameWindow, "Edit": tools_video_edit.VideoEditWindow,
                   "Join": tools_video_edit.JoinWindow}
        many = name in ("Compress", "Resize", "Join")
        try:
            self.open_window(windows[name](paths if many else paths[0], self.notify))
        except UserError as e:
            self.toasts.error(f"Couldn't open {name}", str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.toasts.error(f"Couldn't open {name}", friendly_error(e))

    def open_window(self, w: QWidget):
        if hasattr(w, "submit"):
            w.submit = self.submit
        self.windows.append(w)
        w.destroyed.connect(lambda *_: self.windows.remove(w) if w in self.windows else None)
        if hasattr(w, "present"):
            w.present()
        else:
            w.show()

    def submit(self, action: str, srcs: list, fn, working: str = "Working…", extra: str = "",
               cancellable: bool = False):
        """Run in the background. A spinner card appears only if it takes > 150 ms.
        With `cancellable`, `fn` receives a video.Control and the card shows % and Cancel."""
        ctl = video.Control() if cancellable else None
        state = {"card": None, "finished": False, "progress": None}
        names = Path(srcs[0]).name if len(srcs) == 1 else f"{len(srcs)} files"

        def show_spinner():
            if not state["finished"]:
                state["card"] = self.toasts.new()
                # closed early by the user: the result gets a fresh card instead of a deleted one
                state["card"].closed.connect(lambda *_: state.update(card=None))
                state["card"].working(working, names, on_cancel=ctl.cancel if ctl else None)
                if state["progress"] is not None:
                    state["card"].set_progress(state["progress"])

        def on_progress(frac):
            state["progress"] = frac
            if state["card"] is not None:
                try:
                    state["card"].set_progress(frac)
                except RuntimeError:   # the user closed the card; the job carries on
                    state["card"] = None

        QTimer.singleShot(150, show_spinner)
        job = Job(action, srcs, (lambda: fn(ctl)) if ctl else fn, extra)
        if ctl:
            ctl.on_progress = job.sig.progress.emit   # emitted from the worker, delivered queued
            job.sig.progress.connect(on_progress)

        def cancelled():
            release(job)
            state["finished"] = True
            card = state["card"] or self.toasts.new()
            card.info("Cancelled", "Nothing was saved", 2500)

        job.sig.cancelled.connect(cancelled)

        def done(r):
            release(job)
            state["finished"] = True
            card = state["card"] or self.toasts.new()
            card.done(r)

        def failed(msg):
            release(job)
            state["finished"] = True
            card = state["card"] or self.toasts.new()
            card.error("Couldn't finish", msg)

        job.sig.done.connect(done)
        job.sig.failed.connect(failed)
        self.pool.start(keep(job))

    def notify(self, action: str, srcs: list, outs: list, extra: str = ""):
        """Called by tool windows after they save."""
        self.toasts.new().done(report.summarize(action, srcs, outs, extra))

    # ------------------------------------------------------------ misc
    def _tray_click(self, reason):
        # macOS: a click on the menu-bar icon shows the menu; Windows: click opens a file
        if not IS_MAC and reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.open_dialog()

    def open_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(None, "Choose file(s) for DragShift", QDir.homePath())
        if files:
            self.show_click_menu(files)

    def show_click_menu(self, files: list[str]):
        g = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        pos = QCursor.pos() if g.contains(QCursor.pos()) else g.center()
        self.menu.popup(pos, files)
        self.menu.activateWindow()

    def open_settings(self):
        w = SettingsWindow(self.settings)
        w.changed.connect(self._settings_changed)
        self.open_window(w)

    def _settings_changed(self):
        self.watcher.set_key(self.settings.get("trigger"))
        self.menu.key_name = self.trigger_label().split()[0]
        self.tray.setToolTip(f"{APP_NAME} — press {self.trigger_label()} while dragging a file")

    def show_welcome(self):
        self.open_window(WelcomeWindow(self.settings, self.trigger_label()))


class DragShiftQApplication(QApplication):
    """macOS delivers files from Finder's "Open With", the Dock and `open -a` as FileOpen
    events (not argv)."""
    file_opened = Signal(str)

    def __init__(self, argv):
        super().__init__(argv)
        self.early_files: list[str] = []

    def event(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.FileOpen:
            f = e.file()
            if f:
                self.early_files.append(f)
                self.file_opened.emit(f)
            return True
        return super().event(e)


def mac_setup(qapp):
    # fonts: util.ui_family picks a real installed family. (Substituting the private
    # ".AppleSystemUIFont" made labels draw nothing on macOS 26.)
    try:
        from . import platform_mac
        platform_mac.become_accessory()
        platform_mac.remember_drag_pasteboard()   # ignore a drag left over from before start
    except Exception:
        pass


def send_to_running(payload: dict) -> bool:
    s = QLocalSocket()
    s.connectToServer(IPC_NAME)
    if not s.waitForConnected(300):
        return False
    s.write(json.dumps(payload).encode("utf-8"))
    s.flush()
    s.waitForBytesWritten(500)
    s.disconnectFromServer()
    return True


def setup_logging():
    """Errors go to %LOCALAPPDATA%\\DragShift\\log.txt (pythonw / the .exe have no console)."""
    import faulthandler
    if IS_MAC:
        base = Path.home() / "Library" / "Logs" / "DragShift"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "DragShift"
    base.mkdir(parents=True, exist_ok=True)
    path = base / "log.txt"
    if path.exists() and path.stat().st_size > 1_000_000:
        path.replace(base / "log.old.txt")
    f = open(path, "a", encoding="utf-8", buffering=1)
    f.write(f"\n==== DragShift {VERSION} started {time.strftime('%Y-%m-%d %H:%M:%S')} ====\n")
    if sys.stderr is None or getattr(sys, "frozen", False) or sys.executable.lower().endswith("pythonw.exe"):
        sys.stdout = sys.stderr = f
    faulthandler.enable(f)

    def hook(t, v, tb):
        f.write("Unhandled: " + "".join(traceback.format_exception(t, v, tb)))
    sys.excepthook = hook
    return path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    try:
        setup_logging()
    except Exception:
        pass
    if IS_WIN:
        try:  # crisp taskbar/tray icon grouping
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DragShift.App")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = DragShiftQApplication(argv)
    if IS_MAC:
        mac_setup(qapp)
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(VERSION)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(make_icon())

    if "--selftest" in argv:
        return selftest()
    files = [os.path.abspath(a) for a in argv[1:] if not a.startswith("-") and os.path.exists(a)]
    # already running? hand over and exit (instant: no second UI start-up)
    if send_to_running({"files": files} if files else {"show": "--quiet" not in argv}):
        return 0
    app = DragShiftApp(qapp)
    qapp.file_opened.connect(lambda f: app.queue_files([f]))
    if qapp.early_files:
        app.queue_files(list(qapp.early_files))
    if files:  # e.g. "Send to → DragShift" or drag onto the .exe
        QTimer.singleShot(120, lambda: app.queue_files(files))
    elif not app.settings.get("welcomed"):
        QTimer.singleShot(300, app.show_welcome)
    elif "--quiet" not in argv:
        QTimer.singleShot(400, lambda: app.toasts.info(
            "DragShift is running", f"Drag any file, then press {app.trigger_label()}."))
    return qapp.exec()


def check_text_renders():
    """Labels must really draw: paint text with the UI fonts and count the inked pixels."""
    from PySide6.QtGui import QImage, QPainter, QColor
    from .util import ui_font, ui_family
    for display in (True, False):
        img = QImage(200, 40, QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setFont(ui_font(16, True, display))
        p.setPen(QColor(255, 255, 255))
        p.drawText(img.rect(), Qt.AlignCenter, "WEBP 43.8 KB")
        p.end()
        inked = sum(1 for y in range(0, 40, 2) for x in range(0, 200, 2) if img.pixelColor(x, y).alpha() > 60)
        print(f"font {ui_family(display)!r}: {inked} inked samples")
        if inked < 30:
            raise RuntimeError(f"text does not render with font {ui_family(display)!r}")


def selftest_pdf(d: Path) -> None:
    """Redact a word, check it is gone, then lock and unlock the result."""
    doc = convert.fitz.open()
    doc.new_page().insert_text((72, 72), "Pay Jane Roe 50 dollars")
    doc.save(d / "r.pdf")
    pages = pdf_redact.read_pages(d / "r.pdf")
    out = pdf_redact.redact(d / "r.pdf", pdf_redact.find_text(pages, "jane roe"), [])[0]
    if pdf_redact.read_pages(out)[0].text.split() != ["Pay", "50", "dollars"]:
        raise RuntimeError("redaction removed the wrong text")
    doc = pdf_text.PdfText(d / "r.pdf")
    if doc.edit(0, 0, "Pay Jane Roe 550 dollars").font != "original":
        raise RuntimeError("the PDF's own font was not reused")
    if pdf_redact.read_pages(doc.save()[0])[0].text.strip() != "Pay Jane Roe 550 dollars":
        raise RuntimeError("the PDF text edit was not saved")
    doc.close()
    locked = imaging.protect_pdf(out, "selftest")
    if not pdf_redact.is_locked(locked) or pdf_redact.is_locked(pdf_redact.unlock(locked, "selftest")[0]):
        raise RuntimeError("protect / unlock failed")


def selftest_video(d: Path) -> None:
    """Video needs the bundled ffmpeg: make a 1 s clip with it, run each format, open each tool."""
    import subprocess
    exe = video.ffmpeg_exe()
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)).resolve()
        if bundle not in Path(exe).resolve().parents:
            raise RuntimeError(f"ffmpeg is not the bundled one: {exe}")
    clip = d / "v.mp4"
    subprocess.run([exe, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=854x480:rate=10",
                    "-f", "lavfi", "-i", "sine", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(clip)], check=True, **video._popen_kw())
    for t in video.targets_for(".mp4"):
        video.convert(clip, t, video.Control())
    video.compress(clip, video.Control(), quality="Small")
    n = lambda *a, **k: None
    for w in (tools_video.TrimWindow(clip, n), tools_video.GifWindow(clip, n), tools_video.FrameWindow(clip, n),
              tools_video.CompressVideoWindow([clip], n), tools_video.ResizeVideoWindow([clip], n),
              tools_video_edit.VideoEditWindow(clip, n), tools_video_edit.JoinWindow([clip, clip], n)):
        w.close()
    video_edit.edit(clip, video.Control(), video_edit.EditSpec(rotate=90, crop="1:1", speed=2, fade_in=0.2))
    video_edit.join([clip, clip], video.Control())
    video.keep_sections(clip, video.Control(), [(0, 0.3), (0.6, 1)])
    if video_edit.find_borders(clip) is not None:
        raise RuntimeError("found black borders that aren't there")
    QThreadPool.globalInstance().waitForDone(10000)   # preview frames still loading
    sound = video.extract_audio(clip, "MP3", video.Control())[0]
    for t in audio.targets_for(".mp3"):
        audio.convert(sound, t, video.Control())
    audio.compress(sound, video.Control(), quality="Voice")
    audio.change_volume(sound, video.Control(), "Even out")
    for w in (tools_audio.AudioTrimWindow(sound, n), tools_audio.AudioCompressWindow([sound], n),
              tools_audio.AudioVolumeWindow([sound], n)):
        w.close()
    QThreadPool.globalInstance().waitForDone(10000)   # waveform still loading


def selftest() -> int:
    """Used by CI on the frozen .exe: exercise every library and build the UI, then exit."""
    import tempfile
    from PIL import Image
    try:
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "t.png"
            Image.new("RGBA", (64, 48), (255, 100, 80, 255)).save(src)
            for t in convert.targets_for("image", ".png"):
                convert.convert(src, "image", t)
            pdf = convert.convert(src, "image", "PDF")[0]
            for t in convert.PDF_TARGETS:
                convert.convert(pdf, "pdf", t)
            (Path(d) / "n.txt").write_text("hello")
            docx = convert.convert(Path(d) / "n.txt", "text", "DOCX")[0]
            convert.convert(docx, "docx", "TXT")
            imaging.add_background(convert.open_image(src), imaging.Background())
            imaging.compress_pdf(pdf)
            imaging.protect_pdf(pdf, "pw")
            from . import liquid
            liquid.render(Image.new("RGB", (80, 80)), liquid.sdf_circle(80, 80, 40, 40, 30))
            menu = RadialMenu(lambda p: {"Convert": [Item("PNG")]}, lambda p: "1 KB")
            menu._load([str(src)])
            n = lambda *a, **k: None
            for w in (tools.CropWindow(str(src), n), tools.AddBgWindow(str(src), n), tools.EditWindow(str(src), n),
                      tools.AnnotateWindow(str(src), n), tools.RedactWindow(str(src), n),
                      tools.MetadataWindow(str(src), n), tools.CompressWindow([str(src)], n),
                      tools.ResizeWindow([str(src)], n), tools.ProtectWindow(str(pdf), n),
                      SplitWindow(str(pdf), n), PdfRedactWindow(str(pdf), n),
                      PdfEditWindow(str(pdf), n)):
                w.close()
            ToastStack().info("ok", "ok").dismiss()
            check_text_renders()
            selftest_pdf(Path(d))
            selftest_video(Path(d))
        print("SELFTEST OK")
        return 0
    except Exception:
        traceback.print_exc()
        print("SELFTEST FAILED")
        return 1
