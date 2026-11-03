"""Barra lateral: locais, favoritos (compartilhados com o Nautilus) e dispositivos."""

import os

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from . import utils

URI_TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, 0)]


class Sidebar(Gtk.ScrolledWindow):
    __gsignals__ = {
        "open": (GObject.SignalFlags.RUN_LAST, None, (str, bool)),
        "empty-trash": (GObject.SignalFlags.RUN_LAST, None, ()),
        "drop-uris": (GObject.SignalFlags.RUN_LAST, None, (GObject.TYPE_PYOBJECT, str, int)),
        "error": (GObject.SignalFlags.RUN_LAST, None, (str,)),
    }

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("explora-sidebar")
        self.get_style_context().add_class("sidebar")
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.connect("row-activated", self._on_row_activated)
        self.listbox.connect("button-press-event", self._on_button)
        self.listbox.drag_dest_set(Gtk.DestDefaults.ALL, URI_TARGETS,
                                   Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        self.listbox.connect("drag-data-received", self._on_drop)
        self.add(self.listbox)
        self.current_path = None
        self._rebuild_pending = False

        self.volumes = Gio.VolumeMonitor.get()
        for sig in ("mount-added", "mount-removed", "mount-changed",
                    "volume-added", "volume-removed", "volume-changed"):
            self.volumes.connect(sig, lambda *a: self.queue_rebuild())
        try:
            bfile = Gio.File.new_for_path(utils.bookmarks_file())
            self.bookmark_monitor = bfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.bookmark_monitor.connect("changed", lambda *a: self.queue_rebuild())
        except GLib.Error:
            self.bookmark_monitor = None
        utils.ensure_trash()
        try:
            self.trash_monitor = Gio.File.new_for_path(utils.TRASH_FILES).monitor_directory(
                Gio.FileMonitorFlags.NONE, None)
            self.trash_monitor.connect("changed", lambda *a: self.queue_rebuild())
        except GLib.Error:
            self.trash_monitor = None
        self.rebuild()

    # ---------------------------------------------------------------- montagem
    def queue_rebuild(self):
        if not self._rebuild_pending:
            self._rebuild_pending = True
            GLib.timeout_add(250, self._do_rebuild)

    def _do_rebuild(self):
        self._rebuild_pending = False
        self.rebuild()
        return False

    def rebuild(self):
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        sections = self.cfg["sidebar_sections"]
        size = int(self.cfg["sidebar_icon_size"])

        if sections.get("places", True):
            self._section("Locais")
            self._item("user-home-symbolic", "Pasta pessoal", utils.HOME, "place", size=size)
            for path, icon, label in utils.special_dirs():
                self._item(icon, label, path, "place", size=size)
            trash_icon = "user-trash-full-symbolic" if utils.trash_count() else "user-trash-symbolic"
            self._item(trash_icon, "Lixeira", utils.TRASH_FILES, "trash", size=size)

        if sections.get("bookmarks", True):
            marks = utils.read_bookmarks()
            if marks:
                self._section("Favoritos")
                for path, label in marks:
                    icon = "folder-symbolic" if os.path.isdir(path) else "folder-remote-symbolic"
                    self._item(icon, label, path, "bookmark", size=size)

        if sections.get("devices", True):
            mounts = [m for m in self.volumes.get_mounts() if not m.is_shadowed()]
            unmounted = [v for v in self.volumes.get_volumes() if v.get_mount() is None]
            if mounts or unmounted:
                self._section("Dispositivos")
            for m in mounts:
                root = m.get_root().get_path()
                if not root:
                    continue
                self._item(m.get_symbolic_icon(), m.get_name(), root, "mount",
                           obj=m, ejectable=m.can_unmount() or m.can_eject(), size=size)
            for v in unmounted:
                self._item(v.get_symbolic_icon(), v.get_name(), None, "volume", obj=v, size=size)

        if sections.get("other", True):
            self._section("Outros")
            self._item("drive-harddisk-symbolic", "Computador", "/", "place", size=size)

        self.listbox.show_all()
        self.highlight(self.current_path)

    def _section(self, title):
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.set_activatable(False)
        row.kind = "section"
        row.path = None
        label = Gtk.Label(label=title, xalign=0)
        label.get_style_context().add_class("explora-section")
        label.set_margin_top(10)
        label.set_margin_start(8)
        label.set_margin_bottom(2)
        row.add(label)
        self.listbox.add(row)

    def _item(self, icon, label, path, kind, obj=None, ejectable=False, size=16):
        row = Gtk.ListBoxRow()
        row.kind = kind
        row.path = path
        row.obj = obj
        row.label = label
        box = Gtk.Box(spacing=8)
        box.set_margin_start(6)
        box.set_margin_end(4)
        box.set_margin_top(3)
        box.set_margin_bottom(3)
        if isinstance(icon, str):
            image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
        else:
            image = Gtk.Image.new_from_gicon(icon, Gtk.IconSize.MENU)
        image.set_pixel_size(size)
        box.pack_start(image, False, False, 0)
        text = Gtk.Label(label=label, xalign=0)
        text.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(text, True, True, 0)
        if ejectable:
            btn = Gtk.Button.new_from_icon_name("media-eject-symbolic", Gtk.IconSize.MENU)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_tooltip_text("Ejetar")
            btn.connect("clicked", lambda b: self._eject(obj))
            box.pack_end(btn, False, False, 0)
        row.set_tooltip_text(path or label)
        row.add(box)
        self.listbox.add(row)

    def highlight(self, path):
        self.current_path = path
        target = None
        for row in self.listbox.get_children():
            if getattr(row, "path", None) and path and os.path.realpath(row.path) == os.path.realpath(path):
                target = row
                if row.kind != "place" or path != "/":
                    break
        if target is not None:
            self.listbox.select_row(target)
        else:
            self.listbox.unselect_all()

    # ---------------------------------------------------------------- eventos
    def _on_row_activated(self, listbox, row):
        self._open_row(row, False)

    def _open_row(self, row, new_tab):
        if row.kind == "volume":
            self._mount_volume(row.obj, new_tab)
        elif row.path:
            if row.kind == "trash":
                utils.ensure_trash()
            if not os.path.isdir(row.path):
                self.emit("error", "A pasta “%s” não existe mais." % row.path)
                return
            self.emit("open", row.path, new_tab)

    def _on_button(self, listbox, event):
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        row = listbox.get_row_at_y(int(event.y))
        if row is None or row.kind == "section":
            return False
        if event.button == 2:
            self._open_row(row, True)
            return True
        if event.button == 3:
            self._popup(row, event)
            return True
        return False

    def _popup(self, row, event):
        menu = Gtk.Menu()
        menu.get_style_context().add_class("explora-menu")

        def add(label, cb):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda i: cb())
            menu.append(item)

        add("Abrir", lambda: self._open_row(row, False))
        add("Abrir em nova aba", lambda: self._open_row(row, True))
        if row.kind == "bookmark":
            menu.append(Gtk.SeparatorMenuItem())
            add("Remover dos favoritos", lambda: (utils.remove_bookmark(row.path), self.rebuild()))
        if row.kind == "trash":
            menu.append(Gtk.SeparatorMenuItem())
            add("Esvaziar lixeira", lambda: self.emit("empty-trash"))
        if row.kind == "mount" and row.obj is not None:
            menu.append(Gtk.SeparatorMenuItem())
            add("Desmontar / ejetar", lambda: self._eject(row.obj))
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(event)

    def _on_drop(self, widget, context, x, y, data, info, time):
        uris = data.get_uris() or []
        row = self.listbox.get_row_at_y(y)
        if row is not None and row.path and row.kind != "section":
            self.emit("drop-uris", uris, row.path, int(context.get_selected_action()))
            return
        # Soltar pastas no espaço vazio: viram favoritos.
        added = False
        for uri in uris:
            path = Gio.File.new_for_uri(uri).get_path()
            if path and os.path.isdir(path):
                added = utils.add_bookmark(path) or added
        if added:
            self.rebuild()

    # ------------------------------------------------------------ dispositivos
    def _mount_volume(self, volume, new_tab):
        op = Gtk.MountOperation(parent=self.get_toplevel())

        def done(vol, result):
            try:
                vol.mount_finish(result)
            except GLib.Error as exc:
                self.emit("error", "Não foi possível montar: %s" % exc.message)
                return
            mount = vol.get_mount()
            if mount and mount.get_root().get_path():
                self.emit("open", mount.get_root().get_path(), new_tab)

        volume.mount(Gio.MountMountFlags.NONE, op, None, done)

    def _eject(self, mount):
        op = Gtk.MountOperation(parent=self.get_toplevel())

        def done(m, result):
            try:
                if m.can_eject():
                    m.eject_with_operation_finish(result)
                else:
                    m.unmount_with_operation_finish(result)
            except GLib.Error as exc:
                self.emit("error", "Não foi possível desmontar: %s" % exc.message)

        if mount.can_eject():
            mount.eject_with_operation(Gio.MountUnmountFlags.NONE, op, None, done)
        else:
            mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, op, None, done)
