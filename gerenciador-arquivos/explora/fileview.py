"""Visualização de uma pasta: lista (TreeView) ou grade (IconView).

Uma FileView é o conteúdo de uma aba. Ela carrega a pasta numa thread,
acompanha mudanças no disco (Gio.FileMonitor), gera miniaturas em segundo
plano e mantém o próprio histórico de navegação.
"""

import os
import threading

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango

from . import themes, utils

ATTRS = ",".join([
    "standard::name", "standard::display-name", "standard::type", "standard::size",
    "standard::content-type", "standard::icon", "standard::is-hidden",
    "standard::is-backup", "standard::is-symlink", "time::modified",
    "unix::mode", "unix::uid", "unix::gid",
])

(C_NAME, C_PATH, C_ICON_LIST, C_ICON_GRID, C_GICON, C_IS_DIR, C_SIZE, C_SIZE_STR,
 C_MTIME, C_MTIME_STR, C_TYPE, C_CTYPE, C_HIDDEN, C_PERMS, C_OWNER, C_LOCATION,
 C_SORT_KEY) = range(17)

COLUMN_TYPES = [
    str, str, GdkPixbuf.Pixbuf, GdkPixbuf.Pixbuf, GObject.TYPE_OBJECT, bool,
    GObject.TYPE_INT64, str, float, str, str, str, bool, str, str, str, str,
]

URI_TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, 0)]
DND_ACTIONS = Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK

SEARCH_LIMIT = 5000


def _read_entry(dirpath, info):
    """Executa na thread: converte um GFileInfo em dados simples."""
    name = info.get_name()
    path = os.path.join(dirpath, name)
    is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
    if is_dir:
        try:
            size = len(os.listdir(path))
        except OSError:
            size = -1
    else:
        size = info.get_size()
    mode = info.get_attribute_uint32("unix::mode") if info.has_attribute("unix::mode") else 0
    uid = info.get_attribute_uint32("unix::uid") if info.has_attribute("unix::uid") else None
    gid = info.get_attribute_uint32("unix::gid") if info.has_attribute("unix::gid") else None
    return {
        "name": info.get_display_name() or name,
        "path": path,
        "is_dir": is_dir,
        "size": size,
        "mtime": float(info.get_attribute_uint64("time::modified") or 0),
        "ctype": info.get_content_type() or "",
        "gicon": info.get_icon(),
        "hidden": info.get_is_hidden() or info.get_is_backup(),
        "mode": mode,
        "uid": uid,
        "gid": gid,
        "location": dirpath,
    }


def query_entry(path):
    gfile = Gio.File.new_for_path(path)
    info = gfile.query_info(ATTRS, Gio.FileQueryInfoFlags.NONE, None)
    return _read_entry(os.path.dirname(path), info)


class FileView(Gtk.Box):
    __gsignals__ = {
        "location-changed": (GObject.SignalFlags.RUN_LAST, None, (str,)),
        "selection-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
        "items-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
        "open-files": (GObject.SignalFlags.RUN_LAST, None, (GObject.TYPE_PYOBJECT,)),
        "open-new-tab": (GObject.SignalFlags.RUN_LAST, None, (str,)),
        "context-menu": (GObject.SignalFlags.RUN_LAST, None, (GObject.TYPE_PYOBJECT, bool)),
        "drop-uris": (GObject.SignalFlags.RUN_LAST, None,
                      (GObject.TYPE_PYOBJECT, str, int)),
        "focused": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, cfg, path):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.cfg = cfg
        self.path = None
        self.history_back = []
        self.history_forward = []
        self.monitor = None
        self.generation = 0
        self.rows = {}  # caminho -> Gtk.TreeRowReference (no store)
        self.filter_text = ""
        self.search_mode = False
        self.loading = False
        self.error = None
        self.pending_select = set()
        self._block_selection = False
        self._press_path = None
        self._thumb_queue = []
        self._thumb_lock = threading.Lock()
        self._thumb_thread = None
        self.view_mode = cfg["default_view"]
        self.show_hidden = cfg["show_hidden"]

        self.get_style_context().add_class("explora-view")

        # O store guarda só os itens visíveis; `entries` guarda todos. Não usamos
        # Gtk.TreeModelFilter porque a IconView do GTK 3 guarda iters em cache
        # e eles ficam inválidos quando o filtro muda.
        self.store = Gtk.ListStore(*COLUMN_TYPES)
        self.entries = {}
        self._setup_sorting()

        self.overlay = Gtk.Overlay()
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.overlay.add(self.stack)
        self.message = Gtk.Label()
        self.message.get_style_context().add_class("explora-message")
        self.message.set_halign(Gtk.Align.CENTER)
        self.message.set_valign(Gtk.Align.CENTER)
        self.message.set_no_show_all(True)
        self.overlay.add_overlay(self.message)
        self.overlay.set_overlay_pass_through(self.message, True)
        self.pack_start(self.overlay, True, True, 0)

        self._build_tree()
        self._build_icons()
        self.stack.add_named(self.tree_scroll, "list")
        self.stack.add_named(self.icon_scroll, "grid")
        self.show_all()
        self.set_view_mode(self.view_mode)
        self.apply_config()
        self.load(path, add_history=False)

    # ------------------------------------------------------------------ montagem
    def _build_tree(self):
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_rubber_banding(True)
        self.tree.set_enable_search(True)
        self.tree.set_search_column(C_NAME)
        self.tree.set_headers_clickable(True)
        sel = self.tree.get_selection()
        sel.set_mode(Gtk.SelectionMode.MULTIPLE)
        sel.set_select_function(self._select_function, None)
        sel.connect("changed", self._on_selection_changed)
        self.tree.connect("row-activated", self._on_tree_activated)
        self.tree.connect("button-press-event", self._on_tree_button)
        self.tree.connect("button-release-event", self._on_tree_release)
        self.tree.connect("popup-menu", self._on_popup_menu)
        self.tree.connect("focus-in-event", lambda *a: self.emit("focused"))

        self.columns = {}
        self.renderers = []
        # Nome
        col = Gtk.TreeViewColumn("Nome")
        col.set_expand(True)
        col.set_resizable(True)
        col.set_min_width(180)
        self.icon_renderer = Gtk.CellRendererPixbuf()
        col.pack_start(self.icon_renderer, False)
        col.add_attribute(self.icon_renderer, "pixbuf", C_ICON_LIST)
        text = Gtk.CellRendererText()
        text.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
        col.pack_start(text, True)
        col.add_attribute(text, "text", C_NAME)
        self.renderers += [self.icon_renderer, text]
        for r in (self.icon_renderer, text):
            col.set_cell_data_func(r, self._zebra_func, None)
        self._add_column("name", col)

        def simple(key, title, column, xalign=0.0, width=None):
            renderer = Gtk.CellRendererText()
            renderer.set_property("xalign", xalign)
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            c = Gtk.TreeViewColumn(title, renderer, text=column)
            c.set_resizable(True)
            if width:
                c.set_fixed_width(width)
                c.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            c.set_cell_data_func(renderer, self._zebra_func, None)
            self.renderers.append(renderer)
            self._add_column(key, c)

        simple("size", "Tamanho", C_SIZE_STR, 1.0, 100)
        simple("type", "Tipo", C_TYPE, 0.0, 150)
        simple("modified", "Modificado", C_MTIME_STR, 0.0, 140)
        simple("permissions", "Permissões", C_PERMS, 0.0, 110)
        simple("owner", "Dono", C_OWNER, 0.0, 110)
        simple("location", "Local", C_LOCATION, 0.0, 240)

        self.tree.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK, URI_TARGETS, DND_ACTIONS)
        self._setup_dnd(self.tree)

        self.tree_scroll = Gtk.ScrolledWindow()
        self.tree_scroll.add(self.tree)

    def _add_column(self, key, col):
        col.set_clickable(True)
        col.connect("clicked", self._on_header_clicked, key)
        self.columns[key] = col
        self.tree.append_column(col)

    def _build_icons(self):
        self.icons = Gtk.IconView(model=self.store)
        self.icons.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.icons.set_item_orientation(Gtk.Orientation.VERTICAL)
        self.icons.set_margin(8)
        self.icons.set_row_spacing(4)
        self.icons.set_column_spacing(4)
        self.grid_pix = Gtk.CellRendererPixbuf()
        self.grid_text = Gtk.CellRendererText()
        self.grid_text.set_property("alignment", Pango.Alignment.CENTER)
        self.grid_text.set_property("xalign", 0.5)
        self.grid_text.set_property("yalign", 0.0)
        self.grid_text.set_property("wrap-mode", Pango.WrapMode.WORD_CHAR)
        self.icons.pack_start(self.grid_pix, False)
        self.icons.add_attribute(self.grid_pix, "pixbuf", C_ICON_GRID)
        self.icons.pack_start(self.grid_text, False)
        self.icons.add_attribute(self.grid_text, "text", C_NAME)
        self.icons.connect("item-activated", self._on_icon_activated)
        self.icons.connect("selection-changed", self._on_selection_changed)
        self.icons.connect("button-press-event", self._on_icon_button)
        self.icons.connect("popup-menu", self._on_popup_menu)
        self.icons.connect("focus-in-event", lambda *a: self.emit("focused"))
        self.icons.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK, URI_TARGETS, DND_ACTIONS)
        self._setup_dnd(self.icons)
        self.icon_scroll = Gtk.ScrolledWindow()
        self.icon_scroll.add(self.icons)

    def _setup_dnd(self, widget):
        widget.drag_dest_set(Gtk.DestDefaults.ALL, URI_TARGETS, DND_ACTIONS)
        widget.connect("drag-data-get", self._on_drag_data_get)
        widget.connect("drag-data-delete", lambda w, ctx: w.stop_emission_by_name("drag-data-delete"))
        widget.connect("drag-data-received", self._on_drag_data_received)
        widget.connect("drag-end", self._on_drag_end)

    # ------------------------------------------------------------- configuração
    def apply_config(self, key=None):
        cfg = self.cfg
        for name, col in self.columns.items():
            if name == "name":
                continue
            if name == "location":
                col.set_visible(self.search_mode)
            else:
                col.set_visible(bool(cfg["list_columns"].get(name, False)))
        pad = int(cfg["row_padding"])
        for r in self.renderers:
            r.set_property("ypad", pad)
        self.tree.set_activate_on_single_click(cfg["single_click"])
        self.icons.set_activate_on_single_click(cfg["single_click"])
        self.icons.set_item_width(int(cfg["grid_item_width"]))
        self.grid_text.set_property("wrap-width", max(40, int(cfg["grid_item_width"]) - 10))
        self._zebra = themes.zebra_rgba(cfg) if cfg["zebra_rows"] else None
        if key in (None, "list_icon_size", "grid_icon_size", "show_thumbnails", "theme"):
            self.refresh_icons()
        if key in (None, "date_format", "size_units"):
            self._refresh_texts()
        if key in (None, "sort_by", "sort_desc", "folders_first"):
            self._apply_sort()
        self.tree.queue_draw()
        self.icons.queue_draw()

    def _zebra_func(self, column, cell, model, it, data):
        if self._zebra is not None:
            idx = model.get_path(it).get_indices()[0]
            if idx % 2:
                cell.set_property("cell-background-rgba", self._zebra)
                return
        cell.set_property("cell-background-set", False)

    # ------------------------------------------------------------------ ordenação
    def _setup_sorting(self):
        self.store.set_default_sort_func(self._sort_func, None)

    def _apply_sort(self):
        self.store.set_sort_column_id(Gtk.TREE_SORTABLE_UNSORTED_SORT_COLUMN_ID, Gtk.SortType.ASCENDING)
        self.store.set_sort_column_id(Gtk.TREE_SORTABLE_DEFAULT_SORT_COLUMN_ID, Gtk.SortType.ASCENDING)
        key = self.cfg["sort_by"]
        order = Gtk.SortType.DESCENDING if self.cfg["sort_desc"] else Gtk.SortType.ASCENDING
        for name, col in self.columns.items():
            if name == key:
                col.set_sort_indicator(True)
                col.set_sort_order(order)
            else:
                col.set_sort_indicator(False)

    def _sort_func(self, model, a, b, data):
        get = model.get_value
        if self.cfg["folders_first"]:
            da, db = get(a, C_IS_DIR), get(b, C_IS_DIR)
            if da != db:
                return -1 if da else 1
        key = self.cfg["sort_by"]
        if key == "size":
            va, vb = get(a, C_SIZE), get(b, C_SIZE)
        elif key == "modified":
            va, vb = get(a, C_MTIME), get(b, C_MTIME)
        elif key == "type":
            va, vb = get(a, C_TYPE), get(b, C_TYPE)
        else:
            va, vb = get(a, C_SORT_KEY), get(b, C_SORT_KEY)
        result = (va > vb) - (va < vb)
        if result == 0 and key != "name":
            ka, kb = get(a, C_SORT_KEY), get(b, C_SORT_KEY)
            result = (ka > kb) - (ka < kb)
        return -result if self.cfg["sort_desc"] else result

    def _on_header_clicked(self, col, key):
        if key == "location":
            return
        if self.cfg["sort_by"] == key:
            self.cfg.set("sort_desc", not self.cfg["sort_desc"])
        else:
            self.cfg.data["sort_desc"] = False
            self.cfg.set("sort_by", key)

    # -------------------------------------------------------------------- filtro
    def _visible(self, e):
        if not self.show_hidden and e["hidden"]:
            return False
        if self.filter_text and not self.search_mode:
            if self.filter_text not in e["name"].lower():
                return False
        return True

    def set_show_hidden(self, value):
        if value == self.show_hidden:
            return
        self.show_hidden = value
        self._rebuild_store(keep_selection=True)

    def set_filter_text(self, text):
        self.filter_text = (text or "").lower()
        if self.search_mode:
            return
        self._rebuild_store(keep_selection=True)

    # ----------------------------------------------------------------- navegação
    def load(self, path, add_history=True, select=None):
        path = os.path.abspath(path)
        if add_history and self.path and path != self.path:
            self.history_back.append(self.path)
            self.history_forward.clear()
        previous = self.path
        self.path = path
        self.search_mode = False
        self.filter_text = ""
        self.columns["location"].set_visible(False)
        if select:
            self.pending_select = set(select)
        elif previous and utils.is_inside(previous, path) and previous != path:
            # Subindo de pasta: a pasta de onde viemos fica selecionada.
            child = previous
            while os.path.dirname(child) != path and os.path.dirname(child) != child:
                child = os.path.dirname(child)
            self.pending_select = {child}
        self._start_monitor()
        self._reload()
        self.emit("location-changed", path)

    def reload(self):
        if self.search_mode:
            return
        self.pending_select = set(self.get_selected_paths())
        self._reload()

    def _reload(self):
        self.generation += 1
        gen = self.generation
        self.loading = True
        self.error = None
        self._update_message()
        path = self.path
        thread = threading.Thread(target=self._load_thread, args=(gen, path), daemon=True)
        thread.start()

    def _load_thread(self, gen, path):
        entries = []
        error = None
        try:
            gfile = Gio.File.new_for_path(path)
            enum = gfile.enumerate_children(ATTRS, Gio.FileQueryInfoFlags.NONE, None)
            while True:
                if gen != self.generation:
                    return
                info = enum.next_file(None)
                if info is None:
                    break
                try:
                    entries.append(_read_entry(path, info))
                except Exception:
                    continue
            enum.close(None)
        except GLib.Error as exc:
            error = exc.message
        GLib.idle_add(self._load_done, gen, entries, error)

    def _load_done(self, gen, entries, error):
        if gen != self.generation:
            return False
        self.loading = False
        self.error = error
        self._fill(entries)
        if error:
            self._update_message()
        return False

    def _fill(self, entries):
        self.entries = {e["path"]: e for e in entries}
        self._rebuild_store(scroll_top=True)
        self._queue_thumbnails([(e["path"], e["ctype"]) for e in entries if not e["is_dir"]])

    def _rebuild_store(self, keep_selection=False, scroll_top=False):
        if keep_selection:
            self.pending_select = set(self.get_selected_paths())
        # Desanexar os modelos acelera muito a inserção em pastas grandes.
        self.tree.set_model(None)
        self.icons.set_model(None)
        self.store.set_sort_column_id(Gtk.TREE_SORTABLE_UNSORTED_SORT_COLUMN_ID, Gtk.SortType.ASCENDING)
        self.store.clear()
        self.rows = {}
        for e in self.entries.values():
            if self._visible(e):
                self._append(e)
        self._apply_sort()
        self.tree.set_model(self.store)
        self.icons.set_model(self.store)
        if scroll_top and self.tree.get_realized():
            self.tree.scroll_to_point(0, 0)
        self._update_message()
        self._select_pending(scroll=not keep_selection)
        self.emit("items-changed")
        self.emit("selection-changed")

    def _row_values(self, e):
        cfg = self.cfg
        if e["is_dir"]:
            if e["size"] < 0:
                size_str = ""
            else:
                size_str = "1 item" if e["size"] == 1 else "%d itens" % e["size"]
        else:
            size_str = utils.human_size(e["size"], cfg["size_units"])
        desc = Gio.content_type_get_description(e["ctype"]) if e["ctype"] else ""
        owner = utils.owner_name(e["uid"], e["gid"]) if e["uid"] is not None else ""
        name = e["name"]
        return [
            name, e["path"],
            e.get("thumb_list") or utils.icon_for_gicon(e["gicon"], int(cfg["list_icon_size"])),
            e.get("thumb_grid") or utils.icon_for_gicon(e["gicon"], int(cfg["grid_icon_size"])),
            e["gicon"], e["is_dir"], e["size"], size_str, e["mtime"],
            utils.format_date(e["mtime"], cfg["date_format"]), desc, e["ctype"],
            bool(e["hidden"]), utils.permissions_text(e["mode"]), owner,
            self._location_text(e["location"]), GLib.utf8_collate_key_for_filename(name, -1),
        ]

    def _location_text(self, location):
        if self.path and utils.is_inside(location, self.path):
            rel = os.path.relpath(location, self.path)
            return "." if rel == "." else "./" + rel
        if utils.is_inside(location, utils.HOME):
            return "~" + location[len(utils.HOME):]
        return location

    def _append(self, e):
        it = self.store.append(self._row_values(e))
        self.rows[e["path"]] = Gtk.TreeRowReference.new(self.store, self.store.get_path(it))
        return it

    def _iter_for(self, path):
        ref = self.rows.get(path)
        if ref is None or not ref.valid():
            self.rows.pop(path, None)
            return None
        return self.store.get_iter(ref.get_path())

    def go_back(self):
        if self.history_back:
            target = self.history_back.pop()
            self.history_forward.append(self.path)
            self.load(target, add_history=False)

    def go_forward(self):
        if self.history_forward:
            target = self.history_forward.pop()
            self.history_back.append(self.path)
            self.load(target, add_history=False)

    def go_up(self):
        parent = os.path.dirname(self.path.rstrip(os.sep)) or "/"
        if parent != self.path:
            self.load(parent)

    def can_go_back(self):
        return bool(self.history_back)

    def can_go_forward(self):
        return bool(self.history_forward)

    # ----------------------------------------------------------------- monitor
    def _start_monitor(self):
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None
        try:
            gfile = Gio.File.new_for_path(self.path)
            self.monitor = gfile.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self.monitor.set_rate_limit(500)
            self.monitor.connect("changed", self._on_monitor)
        except GLib.Error:
            self.monitor = None

    def _on_monitor(self, monitor, gfile, other, event):
        if self.search_mode or self.loading:
            return
        path = gfile.get_path()
        if path is None:
            return
        E = Gio.FileMonitorEvent
        if path == self.path:
            if event in (E.DELETED, E.MOVED_OUT, E.RENAMED):
                parent = self.path
                while parent != "/" and not os.path.isdir(parent):
                    parent = os.path.dirname(parent)
                self.load(parent, add_history=False)
            return
        if event in (E.CREATED, E.MOVED_IN):
            self._add_or_update(path)
        elif event in (E.DELETED, E.MOVED_OUT):
            self._remove(path)
        elif event == E.RENAMED:
            self._remove(path)
            if other is not None and other.get_path():
                if os.path.dirname(other.get_path()) == self.path:
                    self._add_or_update(other.get_path())
        elif event in (E.CHANGES_DONE_HINT, E.ATTRIBUTE_CHANGED):
            self._add_or_update(path)

    def _add_or_update(self, path):
        try:
            entry = query_entry(path)
        except GLib.Error:
            return
        old = self.entries.get(path)
        if old is not None and old["mtime"] == entry["mtime"] and old["size"] == entry["size"]:
            entry["thumb_list"] = old.get("thumb_list")
            entry["thumb_grid"] = old.get("thumb_grid")
        self.entries[path] = entry
        it = self._iter_for(path)
        if not self._visible(entry):
            if it is not None:
                self.store.remove(it)
                self.rows.pop(path, None)
        elif it is not None:
            values = self._row_values(entry)
            for col, val in enumerate(values):
                self.store.set_value(it, col, val)
        else:
            self._append(entry)
        if not entry["is_dir"]:
            self._queue_thumbnails([(path, entry["ctype"])])
        if path in self.pending_select:
            self._select_pending()
        self._update_message()
        self.emit("items-changed")

    def _remove(self, path):
        self.entries.pop(path, None)
        it = self._iter_for(path)
        if it is not None:
            self.store.remove(it)
            self.rows.pop(path, None)
            self._update_message()
            self.emit("items-changed")

    # --------------------------------------------------------------- miniaturas
    def refresh_icons(self):
        ls, gs = int(self.cfg["list_icon_size"]), int(self.cfg["grid_icon_size"])
        files = []
        for e in self.entries.values():
            e.pop("thumb_list", None)
            e.pop("thumb_grid", None)
        for row in self.store:
            gicon = row[C_GICON]
            row[C_ICON_LIST] = utils.icon_for_gicon(gicon, ls)
            row[C_ICON_GRID] = utils.icon_for_gicon(gicon, gs)
            if not row[C_IS_DIR]:
                files.append((row[C_PATH], row[C_CTYPE]))
        self._queue_thumbnails(files)

    def _refresh_texts(self):
        units, fmt = self.cfg["size_units"], self.cfg["date_format"]
        for row in self.store:
            if not row[C_IS_DIR]:
                row[C_SIZE_STR] = utils.human_size(row[C_SIZE], units)
            row[C_MTIME_STR] = utils.format_date(row[C_MTIME], fmt)

    def _queue_thumbnails(self, items):
        if not self.cfg["show_thumbnails"] or not items:
            return
        with self._thumb_lock:
            self._thumb_queue.extend(items[:3000])
            if self._thumb_thread is None or not self._thumb_thread.is_alive():
                self._thumb_thread = threading.Thread(target=self._thumb_worker, daemon=True)
                self._thumb_thread.start()

    def _thumb_worker(self):
        while True:
            with self._thumb_lock:
                if not self._thumb_queue:
                    self._thumb_thread = None
                    return
                path, ctype = self._thumb_queue.pop(0)
            gen = self.generation
            gsize = int(self.cfg["grid_icon_size"])
            lsize = int(self.cfg["list_icon_size"])
            max_bytes = int(self.cfg["thumbnail_max_mb"]) * 1024 * 1024
            pix = utils.load_thumbnail(path, ctype, max(gsize, 16), max_bytes)
            if pix is None:
                continue
            w, h = pix.get_width(), pix.get_height()
            scale = lsize / float(max(w, h))
            small = pix.scale_simple(max(1, int(w * scale)), max(1, int(h * scale)),
                                     GdkPixbuf.InterpType.BILINEAR)
            GLib.idle_add(self._set_thumb, gen, path, small, pix)

    def _set_thumb(self, gen, path, small, big):
        if gen != self.generation and not self.search_mode:
            return False
        e = self.entries.get(path)
        if e is not None:
            e["thumb_list"], e["thumb_grid"] = small, big
        it = self._iter_for(path)
        if it is not None:
            self.store.set_value(it, C_ICON_LIST, small)
            self.store.set_value(it, C_ICON_GRID, big)
        return False

    # ------------------------------------------------------------------ busca
    def search_recursive(self, query):
        query = (query or "").strip().lower()
        if not query:
            self.exit_search()
            return
        self.search_mode = True
        self.filter_text = query
        self.columns["location"].set_visible(True)
        self.generation += 1
        gen = self.generation
        self.store.clear()
        self.rows = {}
        self.entries = {}
        self.loading = True
        self._update_message()
        threading.Thread(target=self._search_thread, args=(gen, self.path, query),
                         daemon=True).start()

    def _search_thread(self, gen, root, query):
        batch = []
        found = 0
        for dirpath, dirnames, filenames in os.walk(root):
            if gen != self.generation:
                return
            if not self.show_hidden:
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in dirnames + filenames:
                if query in name.lower():
                    full = os.path.join(dirpath, name)
                    try:
                        batch.append(query_entry(full))
                    except GLib.Error:
                        continue
                    found += 1
                    if len(batch) >= 100:
                        GLib.idle_add(self._search_batch, gen, batch, False)
                        batch = []
                    if found >= SEARCH_LIMIT:
                        GLib.idle_add(self._search_batch, gen, batch, True)
                        return
        GLib.idle_add(self._search_batch, gen, batch, True)

    def _search_batch(self, gen, batch, finished):
        if gen != self.generation:
            return False
        for e in batch:
            if e["path"] not in self.entries:
                self.entries[e["path"]] = e
                if self._visible(e):
                    self._append(e)
        if finished:
            self.loading = False
            self._apply_sort()
        self._update_message()
        self._queue_thumbnails([(e["path"], e["ctype"]) for e in batch if not e["is_dir"]])
        self.emit("items-changed")
        return False

    def exit_search(self):
        if self.search_mode:
            self.search_mode = False
            self.filter_text = ""
            self.columns["location"].set_visible(False)
            self._reload()
        elif self.filter_text:
            self.set_filter_text("")

    # ---------------------------------------------------------------- mensagens
    def _update_message(self):
        text = None
        if self.error:
            text = "Não foi possível abrir esta pasta\n\n%s" % self.error
        elif self.loading and len(self.store) == 0:
            text = "Pesquisando…" if self.search_mode else "Carregando…"
        elif len(self.store) == 0:
            if self.search_mode or self.filter_text:
                text = "Nenhum resultado"
            elif utils.is_trash(self.path):
                text = "A lixeira está vazia"
            else:
                text = "Pasta vazia"
        if text:
            self.message.set_text(text)
            self.message.set_justify(Gtk.Justification.CENTER)
            self.message.show()
        else:
            self.message.hide()

    # --------------------------------------------------------------- modo visual
    def set_view_mode(self, mode):
        selected = self.get_selected_paths() if self.path else []
        self.view_mode = mode
        self.stack.set_visible_child_name(mode)
        if selected:
            self.select_paths(selected)

    def active_widget(self):
        return self.tree if self.view_mode == "list" else self.icons

    def grab_focus_view(self):
        self.active_widget().grab_focus()

    # --------------------------------------------------------------- seleção
    def get_selected_paths(self):
        if self.view_mode == "list":
            model, paths = self.tree.get_selection().get_selected_rows()
        else:
            model, paths = self.store, self.icons.get_selected_items()
        if model is None:
            return []
        result = []
        for p in paths:
            it = model.get_iter(p)
            result.append(model.get_value(it, C_PATH))
        return result

    def get_selected_info(self):
        """[(caminho, é_pasta, tamanho, content_type)] dos selecionados."""
        if self.view_mode == "list":
            model, paths = self.tree.get_selection().get_selected_rows()
        else:
            model, paths = self.store, self.icons.get_selected_items()
        if model is None:
            return []
        out = []
        for p in paths:
            it = model.get_iter(p)
            out.append((model.get_value(it, C_PATH), model.get_value(it, C_IS_DIR),
                        model.get_value(it, C_SIZE), model.get_value(it, C_CTYPE)))
        return out

    def select_all(self):
        if self.view_mode == "list":
            self.tree.get_selection().select_all()
        else:
            self.icons.select_all()

    def unselect_all(self):
        self.tree.get_selection().unselect_all()
        self.icons.unselect_all()

    def select_paths(self, paths, scroll=True):
        self.pending_select = set(paths)
        self._select_pending(scroll)

    def _select_pending(self, scroll=True):
        if not self.pending_select:
            return
        filter_paths = []
        for p in list(self.pending_select):
            it = self._iter_for(p)
            if it is None:
                continue
            filter_paths.append(self.store.get_path(it))
            self.pending_select.discard(p)
        if not filter_paths:
            return
        sel = self.tree.get_selection()
        sel.unselect_all()
        self.icons.unselect_all()
        for fp in filter_paths:
            sel.select_path(fp)
            self.icons.select_path(fp)
        first = filter_paths[0]
        if len(filter_paths) == 1:
            self.tree.set_cursor(first, None, False)
            self.icons.set_cursor(first, None, False)
        if scroll:
            self.tree.scroll_to_cell(first, None, True, 0.3, 0.0)
            self.icons.scroll_to_path(first, True, 0.3, 0.0)

    def _on_selection_changed(self, *args):
        self.emit("selection-changed")

    def _select_function(self, selection, model, path, currently_selected, data):
        return not self._block_selection

    def count_items(self):
        dirs = files = 0
        for row in self.store:
            if row[C_IS_DIR]:
                dirs += 1
            else:
                files += 1
        return dirs, files

    # --------------------------------------------------------------- ativação
    def _activate_filter_path(self, fpath):
        it = self.store.get_iter(fpath)
        path = self.store.get_value(it, C_PATH)
        selected = self.get_selected_paths()
        if path in selected and len(selected) > 1:
            self.emit("open-files", selected)
        else:
            self.emit("open-files", [path])

    def _on_tree_activated(self, tree, fpath, column):
        self._activate_filter_path(fpath)

    def _on_icon_activated(self, icons, fpath):
        self._activate_filter_path(fpath)

    def _path_is_dir(self, fpath):
        it = self.store.get_iter(fpath)
        return self.store.get_value(it, C_IS_DIR), self.store.get_value(it, C_PATH)

    def _on_tree_button(self, tree, event):
        self.emit("focused")
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        if event.button in (8, 9):
            (self.go_back if event.button == 8 else self.go_forward)()
            return True
        hit = tree.get_path_at_pos(int(event.x), int(event.y))
        sel = tree.get_selection()
        if event.button == 3:
            if hit:
                if not sel.path_is_selected(hit[0]):
                    sel.unselect_all()
                    sel.select_path(hit[0])
            else:
                sel.unselect_all()
            self.emit("context-menu", event, bool(hit))
            return True
        if event.button == 2 and hit:
            is_dir, path = self._path_is_dir(hit[0])
            if is_dir:
                self.emit("open-new-tab", path)
            return True
        if event.button == 1:
            if not hit:
                sel.unselect_all()
                return False
            mods = event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
            # Clique num item já selecionado: adia a troca de seleção até soltar
            # o botão, para permitir arrastar vários itens de uma vez.
            if not mods and sel.path_is_selected(hit[0]) and sel.count_selected_rows() > 1:
                self._block_selection = True
                self._press_path = hit[0]
        return False

    def _on_tree_release(self, tree, event):
        if self._block_selection:
            self._block_selection = False
            if self._press_path is not None:
                sel = tree.get_selection()
                sel.unselect_all()
                sel.select_path(self._press_path)
            self._press_path = None
        return False

    def _on_icon_button(self, icons, event):
        self.emit("focused")
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        if event.button in (8, 9):
            (self.go_back if event.button == 8 else self.go_forward)()
            return True
        fpath = icons.get_path_at_pos(int(event.x), int(event.y))
        if event.button == 3:
            if fpath is not None:
                if not icons.path_is_selected(fpath):
                    icons.unselect_all()
                    icons.select_path(fpath)
            else:
                icons.unselect_all()
            self.emit("context-menu", event, fpath is not None)
            return True
        if event.button == 2 and fpath is not None:
            is_dir, path = self._path_is_dir(fpath)
            if is_dir:
                self.emit("open-new-tab", path)
            return True
        return False

    def _on_popup_menu(self, widget):
        self.emit("context-menu", None, bool(self.get_selected_paths()))
        return True

    # ------------------------------------------------------------ arrastar e soltar
    def _on_drag_data_get(self, widget, context, data, info, time):
        uris = [Gio.File.new_for_path(p).get_uri() for p in self.get_selected_paths()]
        data.set_uris(uris)

    def _on_drag_end(self, widget, context):
        self._block_selection = False
        self._press_path = None

    def _on_drag_data_received(self, widget, context, x, y, data, info, time):
        uris = data.get_uris()
        if not uris:
            return
        target = self.path
        if self.search_mode:
            target = None
        fpath = None
        if widget is self.tree:
            hit = self.tree.get_dest_row_at_pos(x, y)
            if hit:
                fpath = hit[0]
        else:
            hit = self.icons.get_dest_item_at_pos(x, y)
            if hit:
                fpath = hit[0]
        if fpath is not None:
            is_dir, path = self._path_is_dir(fpath)
            if is_dir:
                target = path
        if target is None:
            return
        action = context.get_selected_action()
        self.emit("drop-uris", uris, target, int(action))

    # ---------------------------------------------------------------- limpeza
    def destroy_view(self):
        self.generation += 1
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None
        with self._thumb_lock:
            self._thumb_queue.clear()
