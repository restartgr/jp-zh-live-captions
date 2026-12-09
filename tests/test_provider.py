"""Starting with a provider that has no key must not fall back to another one."""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
# Windows-only modules (and Tk, which a build server may lack) are not needed for start().
for name in ("winreg", "credentials", "translator", "tkinter", "tkinter.simpledialog", "tkinter.ttk"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["tkinter"].simpledialog = sys.modules["tkinter.simpledialog"]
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


class FakeApp:
    def __init__(self, provider, keys, dialog_key):
        self.provider, self.keys, self.status = Var(provider), dict(keys), Label()
        self.region = ""
        self.capture = self.translations = None
        self.dialog_key, self.started = dialog_key, None
        self.capture_thread, self.board, self.hide_system = None, app.Board(), Var(True)
        self.toggle = Label()
        self.toggle.config = lambda **kw: None

    def configure_api(self):
        if self.dialog_key:
            self.keys[self.provider.get()] = self.dialog_key
        return bool(self.dialog_key)


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.threads = []
        app.threading.Thread = lambda target, args, daemon: self.threads.append(args) or \
            types.SimpleNamespace(start=lambda: None, is_alive=lambda: False)

    def tearDown(self):
        import threading
        app.threading.Thread = threading.Thread

    def test_cancelled_key_dialog_does_not_start_or_switch(self):
        fake = FakeApp("Azure", {"Google": "g-key", "Azure": ""}, dialog_key=None)
        app.App.start(fake)
        self.assertEqual(fake.provider.get(), "Azure")
        self.assertEqual(self.threads, [])
        self.assertIn("Azure", fake.status.text)

    def test_starts_with_selected_provider_after_key_is_entered(self):
        fake = FakeApp("Azure", {"Google": "g-key", "Azure": ""}, dialog_key="a-key")
        app.App.start(fake)
        capture_args, translation_args = self.threads   # (token, hide, provider), (token, session, key, region, provider)
        self.assertEqual(capture_args[2], "Azure")
        self.assertEqual((translation_args[2], translation_args[4]), ("a-key", "Azure"))
        self.assertEqual(fake.provider.get(), "Azure")


if __name__ == "__main__":
    unittest.main()
