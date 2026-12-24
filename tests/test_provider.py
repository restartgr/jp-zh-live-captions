"""Starting with a provider that has no key must not fall back to another one."""
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
# Windows-only modules (and Tk, which a build server may lack) are not needed for start().
for name in ("winreg", "credentials", "translator", "tkinter", "tkinter.simpledialog", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["tkinter"].simpledialog = sys.modules["tkinter.simpledialog"]
sys.modules["tkinter"].filedialog = sys.modules["tkinter.filedialog"]
sys.modules["tkinter"].messagebox = sys.modules["tkinter.messagebox"]
sys.modules["tkinter"].ttk = sys.modules["tkinter.ttk"]
sys.modules["translator"].translate = lambda *a: ""
import app  # noqa: E402


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Label:
    text = ""

    def config(self, text):
        self.text = text

    def cget(self, _):
        return self.text


class FakeApp:
    def keep_record(self, action):
        return True

    def __init__(self, provider, keys, dialog_key, save_error=None):
        self.provider, self.keys, self.status = Var(provider), dict(keys), Label()
        self.region = ""
        self.capture = self.translations = None
        self.dialog_key, self.save_error = dialog_key, save_error
        self.capture_thread, self.board, self.hide_system = None, app.Board(), Var(True)
        self.toggle = Label()
        self.toggle.config = lambda **kw: None

    def configure_api(self):
        if self.save_error:
            self.status.config(self.save_error)
            return False
        if self.dialog_key:
            self.keys[self.provider.get()] = self.dialog_key
        return bool(self.dialog_key)


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.threads = []
        fake_thread = lambda target, args, daemon: self.threads.append(args) or \
            types.SimpleNamespace(start=lambda: None, is_alive=lambda: False)
        patcher = mock.patch.object(app.threading, "Thread", fake_thread)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cancelled_key_dialog_does_not_start_or_switch(self):
        fake = FakeApp("Azure", {"Google": "g-key", "Azure": ""}, dialog_key=None)
        app.App.start(fake)
        self.assertEqual(fake.provider.get(), "Azure")
        self.assertEqual(self.threads, [])
        self.assertIn("Azure", fake.status.text)

    def test_starts_with_selected_provider_after_key_is_entered(self):
        fake = FakeApp("Azure", {"Google": "g-key", "Azure": ""}, dialog_key="a-key")
        app.App.start(fake)
        capture_args, translation_args = self.threads   # (token, hide, provider), (token, key, region, provider)
        self.assertEqual(capture_args[2], "Azure")
        self.assertEqual((translation_args[1], translation_args[3]), ("a-key", "Azure"))
        self.assertEqual(fake.provider.get(), "Azure")

    def test_credential_save_error_stays_visible(self):
        fake = FakeApp("Azure", {"Google": "g-key", "Azure": ""}, dialog_key=None,
                       save_error="保存系统凭据失败：拒绝访问")
        app.App.start(fake)
        self.assertEqual(fake.status.text, "保存系统凭据失败：拒绝访问")
        self.assertEqual(self.threads, [])


class ThreadRestoredTest(unittest.TestCase):
    def test_real_thread_is_back_after_provider_tests(self):
        import threading
        ran = []
        worker = threading.Thread(target=lambda: ran.append(1))
        worker.start()
        worker.join()
        self.assertEqual(ran, [1])


if __name__ == "__main__":
    unittest.main()
