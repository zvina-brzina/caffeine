#!/usr/bin/env python3
"""
Caffeine — keep your session (and your Teams status) awake.

A minimal system-tray app for Linux (Wayland & X11). When active, it
periodically injects a harmless, invisible key event (F15) through a virtual
input device. That input resets the desktop's idle timer, so the session never
goes idle / never locks, and chat apps therefore never flip your status to
"Away".

No window, no fuss — just a coffee-mug tray icon you can toggle on and off.
A steaming mug means it's active; a cold grey mug means it's paused.
"""

import argparse
import atexit
import os
import signal
import subprocess
import sys

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

APP_NAME = "Caffeine"

# How often to nudge the session, in seconds. Chat apps typically flip you to
# "Away" after ~5 minutes of inactivity, so anything comfortably under that
# works.
DEFAULT_INTERVAL_S = 120
INTERVAL_CHOICES_S = [30, 60, 120, 180, 240]


class Injector:
    """Injects synthetic input events via the kernel uinput device.

    Works on both Wayland and X11 because the events are delivered at the
    kernel input layer (below the display server). Requires write access to
    /dev/uinput (see the bundled udev rule / install.sh).
    """

    def __init__(self):
        self._ui = None
        self._ecodes = None

    def open(self):
        """Create the virtual device. Raises on failure (e.g. no permission)."""
        from evdev import UInput, ecodes

        self._ecodes = ecodes
        # A no-op key (F15) is enough to register as activity while staying
        # completely invisible: it types nothing and isn't bound by default.
        capabilities = {ecodes.EV_KEY: [ecodes.KEY_F15]}
        self._ui = UInput(capabilities, name="caffeine-virtual-input")

    def nudge(self):
        """Emit a single F15 key tap (press + release)."""
        if self._ui is None:
            return
        e = self._ecodes
        self._ui.write(e.EV_KEY, e.KEY_F15, 1)  # press
        self._ui.syn()
        self._ui.write(e.EV_KEY, e.KEY_F15, 0)  # release
        self._ui.syn()

    def close(self):
        if self._ui is not None:
            try:
                self._ui.close()
            finally:
                self._ui = None


def make_icon(active: bool) -> QIcon:
    """Draw a coffee mug. Active = warm mug with rising steam; paused = cold
    grey mug, no steam. Rendered large and scaled down by the tray for crisp
    edges at small sizes."""
    size = 128
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)

    if active:
        body = QColor(165, 110, 78)     # coffee brown (a touch lighter for contrast)
        outline = QColor(74, 46, 34)    # dark roast
        coffee = QColor(74, 46, 34)     # surface of the drink
        steam = QColor(190, 190, 190)
    else:
        body = QColor(150, 150, 150)    # cold grey
        outline = QColor(90, 90, 90)
        coffee = QColor(120, 120, 120)
        steam = None

    pen = QPen(outline)
    pen.setWidth(8)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)

    # Mug body: wide rounded cup filling most of the canvas.
    body_left, body_top, body_w, body_h = 10, 46, 82, 74
    painter.setBrush(body)
    painter.drawRoundedRect(body_left, body_top, body_w, body_h, 12, 12)

    # Coffee surface (an ellipse at the top of the cup).
    painter.setBrush(coffee)
    painter.drawEllipse(body_left + 10, body_top - 9, body_w - 20, 18)

    # Handle: a "C" on the right side of the mug.
    painter.setBrush(Qt.NoBrush)
    handle = QPen(outline)
    handle.setWidth(8)
    painter.setPen(handle)
    painter.drawArc(82, 58, 40, 42, -70 * 16, 140 * 16)

    # Steam wisps (only when active): two bold S-curves.
    if steam is not None:
        steam_pen = QPen(steam)
        steam_pen.setWidth(8)
        steam_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(steam_pen)
        painter.setBrush(Qt.NoBrush)
        for base_x in (30, 49, 68):
            path = QPainterPath(QPointF(base_x, 40))
            path.cubicTo(base_x - 11, 30, base_x + 11, 20, base_x, 12)
            path.cubicTo(base_x - 11, 7, base_x + 11, 4, base_x, 2)
            painter.drawPath(path)

    painter.end()
    return QIcon(pix)


class TrayApp:
    def __init__(self, app: QApplication):
        self.app = app
        self.injector = Injector()
        self.interval_s = DEFAULT_INTERVAL_S
        self.active = False
        self.available = True
        self.error = ""

        # Try to open the virtual input device up front so we can report
        # permission problems immediately.
        try:
            self.injector.open()
        except Exception as exc:  # noqa: BLE001 - surface any failure to the user
            self.available = False
            self.error = str(exc)

        self.timer = QTimer()
        self.timer.timeout.connect(self._on_tick)

        self.tray = QSystemTrayIcon()
        self.tray.setIcon(make_icon(False))
        self.tray.activated.connect(self._on_tray_activated)
        self._build_menu()
        self._refresh()
        self.tray.show()

        if self.available:
            # Purpose of the app is to keep you awake, so start active.
            self.set_active(True)
        else:
            self.tray.showMessage(
                APP_NAME,
                "Cannot access /dev/uinput. Run install.sh, then log out and "
                "back in. Details in the tray menu.",
                QSystemTrayIcon.Critical,
                8000,
            )

    # ---- menu / ui ----------------------------------------------------------

    def _build_menu(self):
        menu = QMenu()

        self.toggle_action = QAction("Active", menu)
        self.toggle_action.setCheckable(True)
        self.toggle_action.toggled.connect(self.set_active)
        self.toggle_action.setEnabled(self.available)
        menu.addAction(self.toggle_action)

        menu.addSeparator()

        interval_menu = menu.addMenu("Interval")
        self.interval_group = QActionGroup(menu)
        self.interval_group.setExclusive(True)
        for secs in INTERVAL_CHOICES_S:
            label = f"{secs} seconds" if secs < 60 else f"{secs // 60} min"
            if secs >= 60 and secs % 60:
                label = f"{secs} seconds"
            act = QAction(label, interval_menu)
            act.setCheckable(True)
            act.setChecked(secs == self.interval_s)
            act.setData(secs)
            act.triggered.connect(lambda _checked, s=secs: self.set_interval(s))
            self.interval_group.addAction(act)
            interval_menu.addAction(act)

        if not self.available:
            menu.addSeparator()
            details = QAction("Show error…", menu)
            details.triggered.connect(self._show_error)
            menu.addAction(details)

        menu.addSeparator()
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)

    def _refresh(self):
        self.tray.setIcon(make_icon(self.active))
        if not self.available:
            self.tray.setToolTip(f"{APP_NAME} — unavailable (no /dev/uinput access)")
        elif self.active:
            self.tray.setToolTip(
                f"{APP_NAME} — keeping you awake (every {self.interval_s}s)"
            )
        else:
            self.tray.setToolTip(f"{APP_NAME} — paused")
        if self.toggle_action.isChecked() != self.active:
            self.toggle_action.blockSignals(True)
            self.toggle_action.setChecked(self.active)
            self.toggle_action.blockSignals(False)

    def _show_error(self):
        QMessageBox.warning(
            None,
            APP_NAME,
            "Could not open the virtual input device (/dev/uinput).\n\n"
            f"{self.error}\n\n"
            "Fix: run ./install.sh (sets up a udev rule and adds you to the "
            "'input' group), then log out and back in.",
        )

    # ---- behaviour ----------------------------------------------------------

    def set_active(self, active: bool):
        if not self.available:
            return
        self.active = active
        if active:
            self.injector.nudge()  # immediate nudge, then on the timer
            self.timer.start(self.interval_s * 1000)
        else:
            self.timer.stop()
        self._refresh()

    def set_interval(self, secs: int):
        self.interval_s = secs
        if self.active:
            self.timer.start(self.interval_s * 1000)
        self._refresh()

    def _on_tick(self):
        try:
            self.injector.nudge()
        except Exception as exc:  # noqa: BLE001
            self.available = False
            self.error = str(exc)
            self.set_active(False)
            self.toggle_action.setEnabled(False)
            self._refresh()
            self.tray.showMessage(
                APP_NAME, f"Input injection failed: {exc}",
                QSystemTrayIcon.Critical, 8000,
            )

    def _on_tray_activated(self, reason):
        # Left click toggles; everything else opens the menu (default).
        if reason == QSystemTrayIcon.Trigger and self.available:
            self.set_active(not self.active)

    def cleanup(self):
        self.timer.stop()
        self.injector.close()

    def quit(self):
        self.cleanup()
        self.app.quit()


# ---- process management (background daemon) -----------------------------


def _runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache")


def _pidfile():
    return os.path.join(_runtime_dir(), "caffeine.pid")


def _logfile():
    d = os.path.join(os.path.expanduser("~/.cache"), "caffeine")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "caffeine.log")


def _read_pid():
    try:
        with open(_pidfile()) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def _alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def do_start() -> int:
    pid = _read_pid()
    if _alive(pid):
        print(f"{APP_NAME} is already running (pid {pid}).")
        return 0
    # Launch the GUI in a fully detached session so the console is freed.
    log = open(_logfile(), "ab")
    proc = subprocess.Popen(
        [sys.executable, os.path.realpath(__file__), "--foreground"],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    with open(_pidfile(), "w") as f:
        f.write(str(proc.pid))
    print(f"{APP_NAME} started (pid {proc.pid}). Stop it with: caffeine stop")
    return 0


def do_stop() -> int:
    pid = _read_pid()
    if not _alive(pid):
        print(f"{APP_NAME} is not running.")
        try:
            os.remove(_pidfile())
        except FileNotFoundError:
            pass
        return 0
    os.kill(pid, signal.SIGTERM)
    print(f"Stopped {APP_NAME} (pid {pid}).")
    try:
        os.remove(_pidfile())
    except FileNotFoundError:
        pass
    return 0


def do_status() -> int:
    pid = _read_pid()
    if _alive(pid):
        print(f"{APP_NAME} is running (pid {pid}).")
        return 0
    print(f"{APP_NAME} is not running.")
    return 1


# ---- the GUI ------------------------------------------------------------


def run_app() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "No system tray is available.")
        return 1

    # Remove our pidfile when this process exits.
    def _cleanup_pidfile():
        if _read_pid() == os.getpid():
            try:
                os.remove(_pidfile())
            except FileNotFoundError:
                pass

    atexit.register(_cleanup_pidfile)

    # Quit cleanly on Ctrl+C and on SIGTERM (e.g. `caffeine stop`).
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    # Wake the Python interpreter periodically so signals get delivered.
    nudge_timer = QTimer()
    nudge_timer.start(250)
    nudge_timer.timeout.connect(lambda: None)

    tray = TrayApp(app)
    app.aboutToQuit.connect(tray.cleanup)
    return app.exec()


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="caffeine",
        description="Keep your session awake so chat apps stay green.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="start",
        choices=["start", "stop", "status"],
        help="start (default): run in the background; "
        "stop: shut the app down; status: check if it's running",
    )
    parser.add_argument(
        "--foreground",
        action="store_true",
        help="run in the foreground instead of detaching "
        "(used internally by 'start')",
    )
    args = parser.parse_args()

    if args.foreground:
        return run_app()
    if args.command == "stop":
        return do_stop()
    if args.command == "status":
        return do_status()
    return do_start()


if __name__ == "__main__":
    sys.exit(main())
