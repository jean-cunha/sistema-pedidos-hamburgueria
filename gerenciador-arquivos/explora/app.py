"""Aplicação GTK: uma instância única que abre janelas."""

import os

from gi.repository import Gio, GLib, Gtk

from . import utils
from .config import APP_ID, APP_NAME, CSS_FILE, Config
from .themes import StyleManager


class ExploraApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        GLib.set_application_name(APP_NAME)
        GLib.set_prgname("explora")
        self.cfg = None
        self.style = None
        self.prefs_window = None
        self.clipboard_mode = None
        self.clipboard_paths = []
        self.clipboard_text = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.cfg = Config()
        self.style = StyleManager(self.cfg, CSS_FILE)
        self.cfg.connect(self._on_config_changed)
        self.apply_keybindings()
        Gtk.IconTheme.get_default().connect("changed", lambda t: utils.clear_icon_cache())

    def do_activate(self):
        self.new_window()

    def do_open(self, files, n_files, hint):
        dirs = []
        for f in files:
            path = f.get_path()
            if not path:
                continue
            if os.path.isdir(path):
                dirs.append(path)
            elif os.path.exists(path):
                dirs.append(os.path.dirname(path))
        self.new_window(dirs or None)

    def new_window(self, paths=None):
        from .window import ExploraWindow
        win = ExploraWindow(self, paths)
        win.present()
        return win

    def set_clipboard(self, mode, paths):
        self.clipboard_mode = mode
        self.clipboard_paths = list(paths)
        if not paths:
            self.clipboard_text = None

    def apply_keybindings(self):
        for action, accel in self.cfg["keybindings"].items():
            self.set_accels_for_action(action, [accel] if accel else [])

    def _on_config_changed(self, key):
        if key in (None, "keybindings"):
            self.apply_keybindings()
        if key in (None, "theme", "accent_color", "font", "corner_radius", "background_image",
                   "custom_css_enabled", "zebra_rows"):
            self.style.apply()
