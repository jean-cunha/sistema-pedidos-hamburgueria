"""Barra de caminho: botões clicáveis (estilo Nautilus) ou campo de texto."""

import os

from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from . import utils


class PathBar(Gtk.Box):
    __gsignals__ = {
        "navigate": (GObject.SignalFlags.RUN_LAST, None, (str,)),
    }

    def __init__(self, cfg):
        super().__init__(spacing=4)
        self.cfg = cfg
        self.path = None
        self.deep_path = None
        self.editing = False
        self.get_style_context().add_class("explora-pathbar")
        self.set_hexpand(True)

        self.stack = Gtk.Stack()
        self.stack.set_hexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(100)
        self.pack_start(self.stack, True, True, 0)

        # Botões
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        self.scroll.set_hexpand(True)
        self.scroll.set_propagate_natural_height(True)
        self.buttons = Gtk.Box()
        self.buttons.get_style_context().add_class("linked")
        self.buttons.set_halign(Gtk.Align.START)
        event = Gtk.EventBox()
        event.add(self.buttons)
        event.connect("button-press-event", self._on_empty_click)
        self.scroll.add(event)
        self.stack.add_named(self.scroll, "buttons")

        # Texto
        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.set_placeholder_text("Digite um endereço (ex.: ~/Documentos ou /media)")
        self.entry.connect("activate", self._on_activate)
        self.entry.connect("key-press-event", self._on_entry_key)
        self.entry.connect("focus-out-event", self._on_focus_out)
        self.entry.connect("changed", self._on_changed)
        self.completion_model = Gtk.ListStore(str)
        completion = Gtk.EntryCompletion(model=self.completion_model)
        completion.set_text_column(0)
        completion.set_inline_completion(True)
        completion.set_popup_single_match(False)
        completion.set_minimum_key_length(1)
        completion.set_match_func(lambda c, key, it, d: True, None)
        self.entry.set_completion(completion)
        self.stack.add_named(self.entry, "entry")

        self.edit_button = Gtk.Button.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        self.edit_button.set_relief(Gtk.ReliefStyle.NONE)
        self.edit_button.set_tooltip_text("Digitar endereço")
        self.edit_button.connect("clicked", lambda b: self.toggle_editing())
        self.pack_start(self.edit_button, False, False, 0)
        self.apply_config()

    def apply_config(self, key=None):
        if self.cfg["pathbar_style"] == "entry":
            self.stack.set_visible_child_name("entry")
            self.edit_button.hide()
            self.editing = True
        else:
            self.editing = False
            self.stack.set_visible_child_name("buttons")
            self.edit_button.show()
        if self.path:
            self.set_path(self.path)

    def set_path(self, path):
        self.path = path
        if not self.entry.has_focus():
            self.entry.set_text(path)
        if self.deep_path is None or not utils.is_inside(self.deep_path, path):
            self.deep_path = path
        self._build_buttons()

    def _build_buttons(self):
        for child in self.buttons.get_children():
            self.buttons.remove(child)
        deep = self.deep_path or self.path
        # Raiz da trilha: lixeira, pasta pessoal ou /
        if utils.is_inside(deep, utils.TRASH_FILES):
            root, root_label, root_icon = utils.TRASH_FILES, "Lixeira", "user-trash-symbolic"
        elif utils.is_inside(deep, utils.HOME):
            root, root_label, root_icon = utils.HOME, "Pasta pessoal", "user-home-symbolic"
        else:
            root, root_label, root_icon = "/", "", "drive-harddisk-symbolic"
        parts = [(root, root_label, root_icon)]
        rel = os.path.relpath(deep, root) if deep != root else ""
        current = root
        if rel and rel != ".":
            for comp in rel.split(os.sep):
                current = os.path.join(current, comp)
                parts.append((current, comp, None))
        last_button = None
        for p, label, icon in parts:
            btn = Gtk.Button()
            box = Gtk.Box(spacing=4)
            if icon:
                box.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON), False, False, 0)
            if label:
                lab = Gtk.Label(label=label)
                lab.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                lab.set_max_width_chars(28)
                lab.set_width_chars(min(len(label), 28))
                box.pack_start(lab, False, False, 0)
            btn.add(box)
            btn.set_tooltip_text(p)
            if p == self.path:
                btn.get_style_context().add_class("explora-current")
                last_button = btn
            btn.connect("clicked", self._on_button_clicked, p)
            self.buttons.pack_start(btn, False, False, 0)
        self.buttons.show_all()
        if last_button is not None:
            GLib.idle_add(self._scroll_to, last_button)

    def _scroll_to(self, button):
        adj = self.scroll.get_hadjustment()
        alloc = button.get_allocation()
        if alloc.x + alloc.width > adj.get_value() + adj.get_page_size():
            adj.set_value(alloc.x + alloc.width - adj.get_page_size())
        elif alloc.x < adj.get_value():
            adj.set_value(alloc.x)
        return False

    def _on_button_clicked(self, btn, path):
        if path != self.path:
            self.emit("navigate", path)

    def _on_empty_click(self, widget, event):
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS:
            self.start_editing()
            return True
        return False

    # ------------------------------------------------------------------ texto
    def toggle_editing(self):
        if self.stack.get_visible_child_name() == "entry" and self.cfg["pathbar_style"] != "entry":
            self.stop_editing()
        else:
            self.start_editing()

    def start_editing(self, text=None):
        self.stack.set_visible_child_name("entry")
        self.entry.set_text(text if text is not None else (self.path or ""))
        self.entry.grab_focus()
        if text is None:
            self.entry.select_region(0, -1)
        else:
            self.entry.set_position(-1)

    def stop_editing(self):
        if self.cfg["pathbar_style"] != "entry":
            self.stack.set_visible_child_name("buttons")
        self.entry.set_text(self.path or "")

    def _on_activate(self, entry):
        target = utils.path_from_uri_or_path(entry.get_text())
        if target:
            if not os.path.isabs(target) and self.path:
                target = os.path.join(self.path, target)
            target = os.path.normpath(target)
            self.emit("navigate", target)
        self.stop_editing()

    def _on_entry_key(self, entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.stop_editing()
            self.emit("navigate", "")  # sinaliza "voltar o foco para a lista"
            return True
        return False

    def _on_focus_out(self, entry, event):
        if self.cfg["pathbar_style"] != "entry":
            GLib.idle_add(self.stop_editing)
        return False

    def _on_changed(self, entry):
        text = entry.get_text()
        expanded = os.path.expanduser(text)
        directory = expanded if expanded.endswith("/") else os.path.dirname(expanded)
        prefix = "" if expanded.endswith("/") else os.path.basename(expanded)
        self.completion_model.clear()
        if not directory or not os.path.isdir(directory):
            return
        try:
            names = sorted(os.listdir(directory), key=str.lower)
        except OSError:
            return
        show_hidden = prefix.startswith(".")
        count = 0
        base = text[: len(text) - len(prefix)]
        for n in names:
            if n.startswith(".") and not show_hidden:
                continue
            if not n.lower().startswith(prefix.lower()):
                continue
            if os.path.isdir(os.path.join(directory, n)):
                self.completion_model.append([base + n + "/"])
                count += 1
                if count >= 200:
                    break
