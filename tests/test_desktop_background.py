"""Lifecycle tests use synthetic windows; actual WebView2/tray needs Windows."""
import unittest
from unittest.mock import Mock, MagicMock
from queue import Queue
from types import SimpleNamespace
from personal_memory.desktop_background import BackgroundWindow, _NativeLifecycle, run_windows, DIRTY, PAGE_READY

class BackgroundWindowTests(unittest.TestCase):
    def setUp(self):
        self.window=Mock()
        self.controller=BackgroundWindow(self.window)
        self.controller.loaded.set()
    def test_close_fails_open_without_live_tray(self):
        self.assertIsNone(self.controller.closing())
        self.window.hide.assert_not_called()
    def test_close_and_minimize_keep_same_window_and_restore(self):
        self.controller.tray_ready.set()
        self.assertIs(self.controller.closing(),False)
        self.window.hide.assert_called_once_with()
        self.controller.minimized()
        self.assertEqual(self.window.hide.call_count,2)
        self.controller.restore()
        self.window.show.assert_called_once_with()
        self.window.restore.assert_called_once_with()
        self.window.run_js.assert_called_with("window.dispatchEvent(new Event('shiyi-resume'))")
    def test_opt_out_and_background_tick(self):
        self.controller.tray_ready.set()
        self.controller.close_to_tray=False
        self.assertIsNone(self.controller.closing())
        self.controller.minimized()
        self.window.hide.assert_not_called()
        self.controller.close_to_tray=True
        self.controller.closing()
        self.controller.tick()
        self.window.run_js.assert_called_with("window.dispatchEvent(new Event('shiyi-background-pulse'))")
        self.controller.restore()
        count=self.window.run_js.call_count
        self.controller.tick()
        self.assertEqual(count,self.window.run_js.call_count)
    def test_failed_hide_does_not_trap_window(self):
        self.controller.tray_ready.set()
        self.window.hide.side_effect=RuntimeError("native view no longer available")
        self.assertIsNone(self.controller.closing())

    def test_close_preference_persists_and_bad_file_fails_safe(self):
        import tempfile
        from pathlib import Path
        from personal_memory.desktop_background import _preference, _store_preference
        with tempfile.TemporaryDirectory() as parent:
            p=Path(parent)/"desktop-window.json"
            self.assertTrue(_preference(p))
            _store_preference(p,False)
            self.assertFalse(_preference(p))
            _store_preference(p,True)
            self.assertTrue(_preference(p))
            p.write_text("invalid")
            self.assertTrue(_preference(p))

    def test_duplicate_launcher_signals_existing_window_without_owning_mutex(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from personal_memory.desktop_background import DesktopInstance
        event,mutex=Mock(),Mock()
        api=SimpleNamespace(GetLastError=Mock(return_value=183))
        events=SimpleNamespace(CreateEvent=Mock(return_value=event),CreateMutex=Mock(return_value=mutex),
                               SetEvent=Mock(),ReleaseMutex=Mock(),WaitForSingleObject=Mock(return_value=0),WAIT_OBJECT_0=0)
        with patch.dict(sys.modules,win32api=api,win32event=events,winerror=SimpleNamespace(ERROR_ALREADY_EXISTS=183)):
            with DesktopInstance("synthetic.db") as duplicate:
                self.assertFalse(duplicate.primary)
                events.SetEvent.assert_called_once_with(event)
            events.ReleaseMutex.assert_not_called()
            event.Close.assert_called_once_with()
            mutex.Close.assert_called_once_with()
            api.GetLastError.return_value=0
            with DesktopInstance("synthetic.db") as primary:
                self.assertTrue(primary.primary)
                self.assertTrue(primary.wait(500))
            events.ReleaseMutex.assert_called_once_with(mutex)
            # A named signal is scoped to this resolved database; no URL/token is stored.
            self.assertTrue(events.CreateEvent.call_args.args[-1].startswith("Local\\Shiyi-Desktop-"))


class Signal:
    def __init__(self):
        self.callbacks = []

    def __iadd__(self, callback):
        self.callbacks.append(callback)
        return self

    def fire(self, *args):
        return [fn(*args) for fn in self.callbacks]


def native_form():
    form = Mock(FormClosing=Signal(), FormClosed=Signal())
    form.webview = Mock(CoreWebView2InitializationCompleted=Signal(), NavigationCompleted=Signal())
    form.Handle.ToInt64.return_value = 42
    return form


class NativeLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.form = native_form()
        self.view = self.form.webview
        self.window = Mock(native=self.form)
        self.timer = Mock(Tick=Signal())
        self.ready = Mock()
        self.controller = BackgroundWindow(self.window)
        self.actions = Queue()
        self.confirm = Mock(return_value=False)
        self.life = _NativeLifecycle(self.controller, self.timer, "user",
                                     self.actions.put, self.ready, self.confirm)

    def loaded(self):
        self.view.ExecuteScriptAsync.return_value = Mock(IsCompleted=True, Result="true")
        self.view.NavigationCompleted.fire(self.view, Mock(IsSuccess=True))
        self.view.ExecuteScriptAsync.assert_called_once_with(PAGE_READY)
        self.assertFalse(self.controller.loaded.is_set())
        self.timer.Tick.fire()
        self.assertTrue(self.controller.loaded.is_set())
        self.ready.assert_called_once()
        self.view.ExecuteScriptAsync.reset_mock()

    def close(self, reason="user"):
        args = Mock(Cancel=False, CloseReason=reason)
        self.form.FormClosing.fire(self.form, args)
        return args.Cancel

    def test_shutdown_never_hides_or_queries_page(self):
        self.loaded()
        self.controller.tray_ready.set()
        self.assertFalse(self.close("WindowsShutDown"))
        self.assertFalse(self.close("ApplicationExitCall"))
        self.window.hide.assert_not_called()
        self.view.ExecuteScriptAsync.assert_not_called()
        self.assertTrue(self.close())
        self.window.hide.assert_called_once()
        self.assertFalse(self.close("WindowsShutDown"))

    def test_close_waits_without_blocking_and_reenters_once(self):
        self.loaded()
        self.controller.close_to_tray = False
        task = SimpleNamespace(IsCompleted=False)  # Result not yet available
        self.view.ExecuteScriptAsync.return_value = task
        self.assertTrue(self.close())
        self.timer.Tick.fire()
        self.assertTrue(self.close())
        self.assertFalse(self.view.Enabled)
        self.view.ExecuteScriptAsync.assert_called_once_with(DIRTY)
        self.form.Close.assert_not_called()
        task.IsCompleted, task.Result = True, "false"
        self.timer.Tick.fire()
        self.form.Close.assert_called_once()
        self.assertFalse(self.close())
        self.confirm.assert_not_called()
        self.window.run_js.assert_not_called()

    def test_tray_quit_cancel_then_confirm(self):
        self.loaded()
        self.controller.tray_ready.set()
        self.assertTrue(self.close())
        self.life.request_exit()
        self.timer.Tick.fire()
        self.actions.get(timeout=2)()
        self.confirm.assert_called_once_with(42, False)
        self.form.Show.assert_called_once()
        self.assertTrue(self.view.Enabled)
        self.assertFalse(self.controller.hidden)
        self.form.Close.assert_not_called()
        self.confirm.return_value = True
        self.life.request_exit()
        self.timer.Tick.fire()
        self.actions.get(timeout=2)()
        self.form.Close.assert_called_once()
        self.assertFalse(self.close())

    def test_timeout_asks_instead_of_discarding_and_shutdown_wins(self):
        self.loaded()
        self.view.ExecuteScriptAsync.return_value = SimpleNamespace(IsCompleted=False)
        self.life.request_exit()
        self.life.deadline = 0
        self.timer.Tick.fire()
        callback = self.actions.get(timeout=2)
        self.confirm.assert_called_once_with(42, True)
        self.assertFalse(self.close("WindowsShutDown"))
        self.form.FormClosed.fire()
        callback()
        self.timer.Dispose.assert_called_once()
        self.form.Close.assert_not_called()
        self.form.Activate.assert_called_once()

    def test_run_windows_falls_back_on_async_failure_timeout_or_wrong_document(self):
        import sys
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        for mode in ("initialization", "navigation", "timeout", "bad_page", "early_close"):
            with self.subTest(mode=mode), TemporaryDirectory() as folder:
                form = native_form()
                events = SimpleNamespace(initialized=Signal(), before_show=Signal(),
                                         minimized=Signal(), shown=Signal())
                timer = Mock(Tick=Signal())
                webview = Mock(settings={})
                webview.create_window.return_value = Mock(native=form, events=events)
                def start(**kwargs):
                    self.assertEqual(events.initialized.fire("edgechromium"), [True])
                    self.assertEqual(events.initialized.fire("mshtml"), [False])
                    events.before_show.fire()
                    self.assertEqual(len(timer.Tick.callbacks), 1)
                    if mode == "early_close":
                        form.FormClosed.fire()
                        return
                    view = form.webview
                    view.CoreWebView2InitializationCompleted.fire(view, Mock(IsSuccess=mode!="initialization"))
                    if mode in ("navigation","bad_page"):
                        view.ExecuteScriptAsync.return_value = Mock(IsCompleted=True, Result="false")
                        view.NavigationCompleted.fire(view, Mock(IsSuccess=mode!="navigation"))
                    with patch("personal_memory.desktop_background.monotonic", return_value=float("inf") if mode=="timeout" else 0):
                        timer.Tick.fire()
                    form.FormClosed.fire()
                webview.start.side_effect = start
                forms = Mock(Timer=Mock(return_value=timer))
                with patch.dict(sys.modules, {"webview":webview, "pystray":Mock(),
                                              "System":Mock(), "System.Windows.Forms":forms,
                                              "PIL":MagicMock()}):
                    result = run_windows(Mock(link="http://127.0.0.1:1234/#synthetic"), Mock(),
                                         Path(folder)/"test.db")
                webview.start.assert_called_once()
                self.assertEqual(len(timer.Tick.callbacks), 1)
                self.assertEqual(result, mode=="early_close")
                self.assertEqual(form.Close.call_count, int(mode!="early_close"))

    def test_workspace_opens_legacy_once_on_failure_or_explicit_browser(self):
        import sys
        from contextlib import nullcontext
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from personal_memory import workspace, desktop_background

        for flags, success, expected in (([], False, 1), (["--browser"], True, 1), ([], True, 0)):
            with self.subTest(flags=flags, success=success), TemporaryDirectory() as folder:
                server = Mock(link="http://127.0.0.1:1234/#synthetic", last_seen=-1000)
                owner = Mock(primary=True)
                with patch.object(workspace, "os", SimpleNamespace(name="nt", environ={})), \
                     patch.object(workspace, "serve", return_value=nullcontext(server)), \
                     patch.object(workspace, "_open_external") as external, \
                     patch.object(desktop_background, "DesktopInstance", return_value=nullcontext(owner)), \
                     patch.object(desktop_background, "run_windows", return_value=success) as native, \
                     patch.object(sys, "argv", ["shiyi", "--db", folder+"/fake.db", *flags]), \
                     patch("ctypes.windll", create=True):
                    workspace.main()
                    self.assertEqual(native.call_count, int(not flags))
                    self.assertEqual(external.call_count, expected)
                    if expected:
                        external.assert_called_once_with(server.link)
                    server.shutdown.assert_called_once()
