"""Windows owner window and notification-area lifecycle.

The same private loopback page stays alive while hidden. No extra permissions,
session files, account login, autostart or AI grant are created.
"""
import hashlib
import json
import os
from pathlib import Path
from threading import Event, Thread
from time import monotonic

WAKE = "window.dispatchEvent(new Event('shiyi-resume'))"
BACKGROUND_WAKE = "window.dispatchEvent(new Event('shiyi-background-pulse'))"


class BackgroundWindow:
    """Small testable controller; native adapters own their event loops."""

    def __init__(self, window, close_to_tray=True):
        self.window = window
        self.close_to_tray = close_to_tray
        self.tray_ready = Event()
        self.loaded = Event()
        self.hidden = False
        self.exiting = False

    def _hide(self):
        if self.exiting or not self.close_to_tray or not self.tray_ready.is_set():
            return False
        try:
            self.window.hide()
            self.hidden = True
            return True
        except Exception:
            # Never cancel a close if the notification-area recovery is unavailable.
            return False

    def closing(self):
        if self._hide():
            return False
        return None

    def minimized(self):
        self._hide()

    def restore(self):
        if self.exiting:
            return
        self.window.show()
        self.window.restore()
        self.hidden = False
        if self.loaded.is_set():
            self.window.run_js(WAKE)

    def tick(self):
        # Hidden WebView timers may be throttled. Wake the existing sync runner;
        # it already enforces its own busy, login, binding and authorization checks.
        if self.hidden and self.loaded.is_set() and not self.exiting:
            self.window.run_js(BACKGROUND_WAKE)


START_TIMEOUT = 20
CHECK_TIMEOUT = 4
# Top-level lexical bindings in the existing owner page. Never copy any form data.
PAGE_READY = ("document.readyState !== 'loading' && typeof dirty === 'boolean' && "
              "typeof discard === 'function' && !!document.getElementById('editForm')")
DIRTY = "typeof dirty === 'boolean' ? dirty : null"


def _confirm_exit(hwnd, unknown):
    """Called on a daemon thread. The native prompt defaults to keeping the editor."""
    import ctypes
    from ctypes import wintypes
    prompt = ctypes.WinDLL("user32").MessageBoxW
    prompt.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    prompt.restype = ctypes.c_int
    message = "无法核对编辑状态，退出可能丢失修改。仍要退出？" if unknown else "放弃尚未保存的修改并退出拾忆？"
    return prompt(hwnd, message, "拾忆", 0x134) == 6  # YESNO | ICONWARNING | DEFBUTTON2


class _NativeLifecycle:
    """pywebview 6.2 WinForms adapter. All form and WebView calls stay on the STA."""
    def __init__(self, controller, timer, user_close, post, on_ready, confirm=_confirm_exit):
        self.controller = controller
        self.form = controller.window.native
        self.timer = timer
        self.user_close = user_close
        self.post = post
        self.on_ready = on_ready
        self.confirm = confirm
        self.failed = False
        self.pending = None
        self.checking = False
        self.deadline = monotonic() + START_TIMEOUT
        self.form.webview.Enabled = False  # no edits during startup validation
        self.form.FormClosing += self.closing
        self.form.FormClosed += self.closed
        self.form.webview.CoreWebView2InitializationCompleted += self.initialized
        self.form.webview.NavigationCompleted += self.navigated
        self.timer.Interval = 100
        self.timer.Tick += self.poll
        self.timer.Start()

    def initialized(self, sender, args):
        if not args.IsSuccess and not self.controller.loaded.is_set():
            self.failed = True

    def navigated(self, sender, args):
        if self.controller.loaded.is_set() or self.controller.exiting:
            return
        if not args.IsSuccess:
            self.failed = True
            return
        try:
            self.pending = sender.ExecuteScriptAsync(PAGE_READY)
        except Exception:
            self.failed = True

    def closed(self, *_):
        self.controller.exiting = True
        self.timer.Dispose()

    def closing(self, sender, args):
        # The generic pywebview closing event drops CloseReason. Never cancel a
        # shutdown/logoff or show a confirmation during an OS-initiated close.
        if args.CloseReason != self.user_close or args.Cancel or self.controller.exiting:
            return
        if not self.controller.loaded.is_set():
            return
        args.Cancel = True
        if not self.checking and self.controller.closing() is not False:
            self.request_exit()

    def request_exit(self):
        if self.controller.exiting or self.checking:
            return
        if not self.controller.loaded.is_set():
            self.finish(True)
            return
        self.checking = True
        self.deadline = monotonic() + CHECK_TIMEOUT
        self.form.webview.Enabled = False  # no edits between the snapshot and Close
        try:
            self.pending = self.form.webview.ExecuteScriptAsync(DIRTY)
        except Exception:
            self.pending = None
        self.timer.Start()

    def poll(self, *_):
        # Never call Wait(), run_js() or read a live Task.Result on the GUI thread.
        if self.controller.exiting:
            return
        starting = not self.controller.loaded.is_set()
        if not starting and not self.checking:
            return
        expired = monotonic() >= self.deadline
        if not expired and not self.failed:
            if self.pending is None and starting:
                return
            if self.pending is not None and not self.pending.IsCompleted:
                return
        self.timer.Stop()
        result = None
        if self.pending is not None and not self.failed and not expired:
            try:
                result = self.pending.Result  # WebView2 returns JSON text
            except Exception:
                pass
        self.pending = None
        if starting:
            if result == "true":
                self.form.webview.Enabled = True
                self.controller.loaded.set()
                self.on_ready()
            else:
                self.failed = True
                self.finish(True)
        elif result == "false":
            self.finish(True)
        else:
            if self.controller.hidden:
                self.form.Show()
                self.form.restore()
                self.controller.hidden = False
            self.form.Activate()
            hwnd = self.form.Handle.ToInt64()

            def ask():
                approved = False
                try:
                    approved = self.confirm(hwnd, result != "true")
                finally:
                    if not self.controller.exiting:
                        self.post(lambda: self.finish(approved))

            Thread(target=ask, daemon=True, name="ShiyiConfirmExit").start()

    def finish(self, approved):
        if self.controller.exiting:
            return
        self.checking = False
        if approved:
            self.controller.exiting = True
            self.form.Close()
        else:
            self.form.webview.Enabled = True
            self.form.Activate()


class DesktopInstance:
    """Same database, same Windows session: launch again restores the first window."""
    def __init__(self, path):
        import win32api, win32event, winerror
        self.events, self.api = win32event, win32api
        scope = hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode("utf-8")).hexdigest()
        prefix = "Local\\Shiyi-Desktop-" + scope
        self.signal = win32event.CreateEvent(None, False, False, prefix+"-show")
        self.mutex = None
        try:
            self.mutex = win32event.CreateMutex(None, True, prefix+"-owner")
            self.primary = win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS
            if not self.primary:
                win32event.SetEvent(self.signal)
        except BaseException:
            self.signal.Close()
            if self.mutex is not None:
                self.mutex.Close()
            raise

    def wait(self, milliseconds):
        return self.events.WaitForSingleObject(self.signal, milliseconds) == self.events.WAIT_OBJECT_0

    def close(self):
        try:
            if self.primary:
                self.events.ReleaseMutex(self.mutex)
        finally:
            self.mutex.Close()
            self.signal.Close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _preference(path):
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        return data.get("close_to_tray",True) is not False
    except (OSError,ValueError,AttributeError):
        return True


def _store_preference(path, value):
    from .backup import write_file
    write_file(path,json.dumps({"close_to_tray":bool(value)}).encode("utf-8"))


def run_windows(server, instance, db):
    """Returns False only when WebView2 cannot initialize, permitting browser fallback."""
    try:
        import webview
        import pystray
        from PIL import Image
    except ImportError:
        return False

    webview.settings.update(ALLOW_DOWNLOADS=True, ALLOW_FILE_URLS=False,
                            OPEN_EXTERNAL_LINKS_IN_BROWSER=True,
                            IGNORE_SSL_ERRORS=False, REMOTE_DEBUGGING_PORT=None)
    config=Path(db).parent/"desktop-window.json"
    picture=Path(__file__).resolve().parent/"web"/"memory.ico"
    if not picture.is_file():
        picture=Path(__file__).resolve().parent.parent/"memory.ico"
    # App and tray show the same installed brand icon; a packaged copy is explicit.
    try:
        with Image.open(picture) as source:
            image=source.convert("RGBA").copy()
    except OSError:
        image=Image.new("RGBA",(32,32),(50,30,43,255))

    window=webview.create_window("拾忆",server.link,width=1160,height=800,
                                 min_size=(640,480),text_select=True,zoomable=True,
                                 background_color="#211822",confirm_close=False)
    controller=BackgroundWindow(window,_preference(config))
    stopped=Event()
    lifecycle = None

    def install_native():
        # pywebview 6.2 calls before_show synchronously on its WinForms STA.
        # Its generic closing callback does not include FormClosingEventArgs.
        nonlocal lifecycle
        try:
            from System import Action
            from System.Windows.Forms import CloseReason, Timer

            def post(callback):
                if not controller.exiting:
                    try:
                        window.native.BeginInvoke(Action(callback))
                    except Exception:
                        if not controller.exiting:
                            raise

            lifecycle = _NativeLifecycle(controller, Timer(), CloseReason.UserClosing,
                                         post, start_background)
        except Exception:
            # pywebview logs and swallows event errors. Close after Shown so
            # its WinForms loop unwinds before the caller opens a browser.
            window.events.shown += window.destroy

    def request_exit(*_):
        if lifecycle:
            lifecycle.post(lifecycle.request_exit)

    def minimize():
        if lifecycle is not None and not lifecycle.checking:
            controller.minimized()

    window.events.initialized += lambda renderer: renderer == "edgechromium"
    window.events.before_show += install_native
    window.events.minimized += minimize

    def toggle(icon, item):
        controller.close_to_tray=not controller.close_to_tray
        try:
            _store_preference(config,controller.close_to_tray)
        except OSError:
            pass
        icon.update_menu()

    menu=pystray.Menu(
        pystray.MenuItem("打开拾忆",lambda *_:controller.restore(),default=True),
        pystray.MenuItem("关闭窗口时后台运行",toggle,checked=lambda _:controller.close_to_tray),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出拾忆",request_exit),
    )
    tray=pystray.Icon("Shiyi",image,"拾忆",menu)

    def worker():
        last=monotonic()
        while not stopped.is_set():
            try:
                if instance.wait(500) and not stopped.is_set():
                    controller.restore()
                if monotonic()-last>=30:
                    controller.tick()
                    last=monotonic()
            except Exception:
                # A disappearing view/OS shutdown must not take down the server.
                if stopped.wait(1):
                    break

    def tray_loop():
        def setup(icon):
            icon.visible=True
            controller.tray_ready.set()
        try:
            tray.run(setup=setup)
        finally:
            controller.tray_ready.clear()
            if controller.hidden and not stopped.is_set() and not controller.exiting:
                try:
                    controller.restore()
                except Exception:
                    pass

    threads=[]
    def start_background():
        for target in (tray_loop,worker):
            t=Thread(target=target,daemon=True,name="ShiyiBackground")
            threads.append(t)
            t.start()

    try:
        webview.start(gui="edgechromium",private_mode=True,
                      debug=False,icon=str(picture) if picture.is_file() else None)
        # An intentional close before load should not open another window.
        return lifecycle is not None and not lifecycle.failed and (
            controller.loaded.is_set() or controller.exiting)
    except Exception:
        if controller.loaded.is_set():
            raise
        return False
    finally:
        stopped.set()
        controller.exiting=True
        if controller.tray_ready.is_set():
            tray.stop()
        for t in threads:
            t.join(timeout=2)
