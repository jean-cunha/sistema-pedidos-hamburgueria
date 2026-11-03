"""Janela principal: abas, painel duplo, barra lateral, ações e menus."""

import os
import re
import shlex
import subprocess
import threading

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from . import dialogs, fileops, utils
from .config import ACTION_LABELS, APP_NAME, TOOLBAR_BUTTONS
from .fileview import FileView
from .pathbar import PathBar
from .sidebar import Sidebar

LIST_SIZES = [16, 24, 32, 48, 64]
GRID_SIZES = [32, 48, 64, 96, 128, 192, 256]
EXEC_TYPES = {
    "application/x-executable", "application/x-sharedlib", "application/x-pie-executable",
    "application/vnd.appimage", "application/x-appimage",
}
SCRIPT_TYPES = {"application/x-shellscript", "text/x-python", "text/x-python3", "application/x-perl"}
SORT_LABELS = [("name", "Nome"), ("size", "Tamanho"), ("modified", "Data de modificação"), ("type", "Tipo")]


class ExploraWindow(Gtk.ApplicationWindow):
    def __init__(self, app, paths=None):
        super().__init__(application=app, title=APP_NAME)
        self.app = app
        self.cfg = app.cfg
        self.active_nb = None
        self._size_save_id = 0
        self._sidebar_save_id = 0
        self._ignore_paned = False
        self.task_rows = {}
        self.get_style_context().add_class("explora-window")
        self.set_icon_name("system-file-manager")
        self.set_default_size(int(self.cfg["window_width"]), int(self.cfg["window_height"]))
        if self.cfg["window_maximized"]:
            self.maximize()

        self._build_actions()
        self._build_ui()
        self._config_cb = self._on_config_changed
        self.cfg.connect(self._config_cb)
        self.connect("destroy", self._on_destroy)
        self.connect("delete-event", self._on_delete)
        self.connect("key-press-event", self._on_key_press)

        start = paths or [self._start_folder()]
        for i, p in enumerate(start):
            self.new_tab(p, switch=(i == 0))
        if self.cfg["dual_pane"]:
            self._set_dual(True)
        self.show_all()
        self._apply_visibility()
        self._layout_sidebar()
        self.current_view().grab_focus_view()

    def _start_folder(self):
        p = os.path.expanduser(self.cfg["start_folder"] or "~")
        return p if os.path.isdir(p) else utils.HOME

    # ================================================================ interface
    def _build_ui(self):
        self.left_box = Gtk.Box(spacing=2)
        self.right_box = Gtk.Box(spacing=2)
        self.pathbar = PathBar(self.cfg)
        self.pathbar.connect("navigate", self._on_pathbar_navigate)
        self.toolbar = Gtk.Box(spacing=6)
        self.toolbar.pack_start(self.left_box, False, False, 0)
        self.toolbar.pack_start(self.pathbar, True, True, 0)
        self.toolbar.pack_end(self.right_box, False, False, 0)
        self.toolbar.set_hexpand(True)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(vbox)
        self.using_headerbar = bool(self.cfg["use_headerbar"])
        if self.using_headerbar:
            self.header = Gtk.HeaderBar()
            self.header.set_show_close_button(True)
            self.header.set_custom_title(self.toolbar)
            self.header.get_style_context().add_class("explora-toolbar")
            self.set_titlebar(self.header)
        else:
            self.header = None
            self.toolbar.set_border_width(6)
            self.toolbar.get_style_context().add_class("explora-toolbar")
            self.toolbar.get_style_context().add_class("toolbar")
            vbox.pack_start(self.toolbar, False, False, 0)
        self._build_toolbar()

        # Pesquisa
        self.searchbar = Gtk.SearchBar()
        self.searchbar.set_show_close_button(True)
        sbox = Gtk.Box(spacing=8)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_width_chars(36)
        self.search_entry.set_placeholder_text("Filtrar nesta pasta…")
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.search_entry.connect("stop-search", lambda e: self._close_search())
        self.search_entry.connect("activate", self._on_search_activate)
        self.search_recursive = Gtk.CheckButton(label="Incluir subpastas")
        self.search_recursive.connect("toggled", self._on_search_changed)
        sbox.pack_start(self.search_entry, False, False, 0)
        sbox.pack_start(self.search_recursive, False, False, 0)
        self.searchbar.add(sbox)
        self.searchbar.connect_entry(self.search_entry)
        self.searchbar.connect("notify::search-mode-enabled", self._on_search_mode)
        vbox.pack_start(self.searchbar, False, False, 0)

        # Barra da lixeira
        self.trash_bar = Gtk.InfoBar()
        self.trash_bar.set_message_type(Gtk.MessageType.OTHER)
        trash_label = Gtk.Label(label="Itens na lixeira podem ser restaurados ao local original.")
        trash_label.show()
        self.trash_bar.get_content_area().add(trash_label)
        self.trash_bar.add_button("Restaurar selecionados", 1)
        self.trash_bar.add_button("Esvaziar lixeira", 2)
        self.trash_bar.connect("response", self._on_trash_bar)
        self.trash_bar.set_no_show_all(True)
        vbox.pack_start(self.trash_bar, False, False, 0)

        # Barra lateral + painéis
        self.main_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.main_paned.connect("notify::position", self._on_sidebar_moved)
        self.sidebar = Sidebar(self.cfg)
        self.sidebar.connect("open", self._on_sidebar_open)
        self.sidebar.connect("empty-trash", lambda s: self._empty_trash())
        self.sidebar.connect("drop-uris", lambda s, u, d, a: self.handle_drop(u, d, a))
        self.sidebar.connect("error", lambda s, msg: dialogs.error(self, msg))
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.panes = Gtk.Paned(orientation=self._pane_orientation())
        self.notebooks = [self._make_notebook(), self._make_notebook()]
        self.panes.pack1(self.notebooks[0], True, False)
        self.panes.pack2(self.notebooks[1], True, False)
        self.active_nb = self.notebooks[0]
        self.content.pack_start(self.panes, True, True, 0)
        vbox.pack_start(self.main_paned, True, True, 0)

        # Progresso
        self.progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.progress_box.set_border_width(6)
        self.progress_box.get_style_context().add_class("explora-progress")
        self.progress_box.set_no_show_all(True)
        vbox.pack_start(self.progress_box, False, False, 0)

        # Barra de status
        self.statusbar = Gtk.Box(spacing=12)
        self.statusbar.get_style_context().add_class("explora-statusbar")
        self.status_left = Gtk.Label(xalign=0)
        self.status_left.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_right = Gtk.Label(xalign=1)
        self.statusbar.pack_start(self.status_left, True, True, 0)
        self.statusbar.pack_end(self.status_right, False, False, 0)
        vbox.pack_start(self.statusbar, False, False, 0)

    def _pane_orientation(self):
        if self.cfg["dual_pane_orientation"] == "vertical":
            return Gtk.Orientation.VERTICAL
        return Gtk.Orientation.HORIZONTAL

    def _make_notebook(self):
        nb = Gtk.Notebook()
        nb.set_scrollable(True)
        nb.set_show_border(False)
        nb.set_group_name("explora-%d" % id(self))
        nb.connect("switch-page", self._on_switch_page)
        nb.connect("page-added", lambda n, c, i: self._update_tabs())
        nb.connect("page-removed", self._on_page_removed)
        add = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
        add.set_relief(Gtk.ReliefStyle.NONE)
        add.set_tooltip_text("Nova aba")
        add.connect("clicked", lambda b: self.new_tab(self._view_of(nb).path if self._view_of(nb) else utils.HOME, nb=nb))
        add.show()
        nb.set_action_widget(add, Gtk.PackType.END)
        nb.set_tab_pos(self._tab_pos())
        return nb

    def _tab_pos(self):
        return {"top": Gtk.PositionType.TOP, "bottom": Gtk.PositionType.BOTTOM,
                "left": Gtk.PositionType.LEFT, "right": Gtk.PositionType.RIGHT}.get(
            self.cfg["tab_position"], Gtk.PositionType.TOP)

    def _build_toolbar(self):
        for box in (self.left_box, self.right_box):
            for child in box.get_children():
                box.remove(child)
        self.view_button = None
        labels = self.cfg["show_button_labels"]
        for item in self.cfg["toolbar"]:
            if not item.get("visible"):
                continue
            bid = item["id"]
            if bid not in TOOLBAR_BUTTONS:
                continue
            icon, tip, action = TOOLBAR_BUTTONS[bid]
            if bid == "menu":
                btn = Gtk.MenuButton()
                btn.set_menu_model(self._main_menu())
                btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            elif bid in ("hidden", "dual", "sidebar"):
                btn = Gtk.ToggleButton()
                btn.set_action_name(action)
                btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            else:
                btn = Gtk.Button()
                btn.set_action_name(action)
                btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
                if bid == "view":
                    self.view_button = btn
            if labels:
                btn.set_label(tip)
                btn.set_always_show_image(True)
            btn.set_tooltip_text(self._tooltip(tip, action))
            btn.set_focus_on_click(False)
            box = self.left_box if item.get("side") == "left" else self.right_box
            box.pack_start(btn, False, False, 0)
        self.left_box.show_all()
        self.right_box.show_all()
        self._update_view_button()

    def _tooltip(self, text, action):
        accel = self.cfg["keybindings"].get(action or "", "")
        if accel:
            key, mods = Gtk.accelerator_parse(accel)
            if key:
                return "%s (%s)" % (text, Gtk.accelerator_get_label(key, mods))
        return text

    def _main_menu(self):
        menu = Gio.Menu()
        s1 = Gio.Menu()
        s1.append("Nova janela", "win.new-window")
        s1.append("Nova aba", "win.new-tab")
        s1.append("Nova pasta", "win.new-folder")
        menu.append_section(None, s1)
        s2 = Gio.Menu()
        s2.append("Mostrar arquivos ocultos", "win.toggle-hidden")
        s2.append("Barra lateral", "win.toggle-sidebar")
        s2.append("Painel duplo", "win.dual-pane")
        sort = Gio.Menu()
        for key, label in SORT_LABELS:
            sort.append(label, "win.sort::%s" % key)
        opts = Gio.Menu()
        opts.append("Ordem decrescente", "win.sort-desc")
        opts.append("Pastas primeiro", "win.folders-first")
        sort.append_section(None, opts)
        s2.append_submenu("Ordenar por", sort)
        view = Gio.Menu()
        view.append("Lista", "win.view-list")
        view.append("Grade", "win.view-grid")
        view.append("Aumentar ícones", "win.zoom-in")
        view.append("Diminuir ícones", "win.zoom-out")
        s2.append_submenu("Visualização", view)
        menu.append_section(None, s2)
        s3 = Gio.Menu()
        s3.append("Abrir terminal aqui", "win.terminal")
        s3.append("Adicionar aos favoritos", "win.bookmark")
        s3.append("Esvaziar lixeira", "win.empty-trash")
        menu.append_section(None, s3)
        s4 = Gio.Menu()
        s4.append("Preferências e personalização", "win.preferences")
        s4.append("Sobre o %s" % APP_NAME, "win.about")
        menu.append_section(None, s4)
        return menu

    # ================================================================== ações
    def _build_actions(self):
        simple = {
            "back": lambda: self.current_view().go_back(),
            "forward": lambda: self.current_view().go_forward(),
            "up": lambda: self.current_view().go_up(),
            "home": lambda: self.current_view().load(utils.HOME),
            "reload": lambda: self.current_view().reload(),
            "location": lambda: self.pathbar.start_editing(),
            "search": self._toggle_search,
            "new-tab": lambda: self.new_tab(self.current_view().path),
            "close-tab": lambda: self.close_tab(self.current_view()),
            "next-tab": lambda: self._cycle_tab(1),
            "prev-tab": lambda: self._cycle_tab(-1),
            "new-window": lambda: self.app.new_window([self.current_view().path]),
            "new-folder": self._new_folder,
            "new-file": self._new_file,
            "copy": lambda: self._to_clipboard("copy"),
            "cut": lambda: self._to_clipboard("cut"),
            "paste": self._paste,
            "copy-path": self._copy_path,
            "select-all": lambda: self.current_view().select_all(),
            "rename": self._rename,
            "trash": self._trash,
            "delete": self._delete,
            "view-list": lambda: self._set_view_mode("list"),
            "view-grid": lambda: self._set_view_mode("grid"),
            "toggle-view": lambda: self._set_view_mode(
                "grid" if self.current_view().view_mode == "list" else "list"),
            "zoom-in": lambda: self._zoom(1),
            "zoom-out": lambda: self._zoom(-1),
            "switch-pane": self._switch_pane,
            "terminal": self._open_terminal,
            "properties": self._properties,
            "preferences": self._preferences,
            "bookmark": self._bookmark,
            "about": self._about,
            "open": lambda: self.open_paths(self.current_view(), self.current_view().get_selected_paths()),
            "open-new-tab": self._open_selected_in_tabs,
            "open-with": self._open_with,
            "open-location": self._open_item_location,
            "restore": self._restore,
            "empty-trash": self._empty_trash,
            "compress": self._compress,
            "extract": self._extract,
            "paste-into": self._paste_into,
        }
        for name, cb in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda a, p, cb=cb: cb())
            self.add_action(action)

        def toggle(name, key, apply):
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", bool(self.cfg[key])))
            action.connect("change-state", lambda a, v: (a.set_state(v), apply(v.get_boolean())))
            self.add_action(action)

        toggle("toggle-hidden", "show_hidden", lambda v: self.cfg.set("show_hidden", v))
        toggle("toggle-sidebar", "show_sidebar", lambda v: self.cfg.set("show_sidebar", v))
        toggle("dual-pane", "dual_pane", lambda v: self.cfg.set("dual_pane", v))
        toggle("sort-desc", "sort_desc", lambda v: self.cfg.set("sort_desc", v))
        toggle("folders-first", "folders_first", lambda v: self.cfg.set("folders_first", v))
        sort = Gio.SimpleAction.new_stateful("sort", GLib.VariantType.new("s"),
                                             GLib.Variant("s", self.cfg["sort_by"]))
        sort.connect("change-state", lambda a, v: (a.set_state(v), self.cfg.set("sort_by", v.get_string())))
        self.add_action(sort)

    def _sync_action_states(self):
        for name, key in (("toggle-hidden", "show_hidden"), ("toggle-sidebar", "show_sidebar"),
                          ("dual-pane", "dual_pane"), ("sort-desc", "sort_desc"),
                          ("folders-first", "folders_first")):
            action = self.lookup_action(name)
            if action.get_state().get_boolean() != bool(self.cfg[key]):
                action.set_state(GLib.Variant("b", bool(self.cfg[key])))
        sort = self.lookup_action("sort")
        if sort.get_state().get_string() != self.cfg["sort_by"]:
            sort.set_state(GLib.Variant("s", self.cfg["sort_by"]))

    def _enable(self, name, value):
        action = self.lookup_action(name)
        if action is not None:
            action.set_enabled(bool(value))

    def _update_actions(self):
        view = self.current_view()
        if view is None:
            return
        sel = view.get_selected_paths()
        self._enable("back", view.can_go_back())
        self._enable("forward", view.can_go_forward())
        self._enable("up", view.path != "/")
        for name in ("copy", "cut", "trash", "delete", "copy-path", "open", "open-with"):
            self._enable(name, bool(sel))
        self._enable("rename", len(sel) == 1)
        self._enable("paste", bool(self.app.clipboard_paths) or True)
        self._enable("restore", bool(sel) and utils.is_trash(view.path))

    # ========================================================= teclado e foco
    def _on_key_press(self, win, event):
        focus = self.get_focus()
        # Campos de texto recebem as teclas antes dos atalhos (Ctrl+C, Delete...).
        if isinstance(focus, (Gtk.Editable, Gtk.TextView)):
            if self.propagate_key_event(event):
                return True
        return False

    # ================================================================== abas
    def _view_of(self, nb):
        idx = nb.get_current_page()
        return nb.get_nth_page(idx) if idx >= 0 else None

    def current_view(self):
        view = self._view_of(self.active_nb) if self.active_nb else None
        if view is None:
            view = self._view_of(self.notebooks[0])
        return view

    def all_views(self):
        for nb in self.notebooks:
            for i in range(nb.get_n_pages()):
                yield nb.get_nth_page(i)

    def new_tab(self, path, nb=None, switch=True):
        nb = nb or self.active_nb or self.notebooks[0]
        if not os.path.isdir(path):
            path = utils.HOME
        view = FileView(self.cfg, path)
        view.connect("location-changed", self._on_view_location)
        view.connect("selection-changed", self._on_view_selection)
        view.connect("items-changed", self._on_view_items)
        view.connect("open-files", lambda v, paths: self.open_paths(v, paths))
        view.connect("open-new-tab", lambda v, p: self.new_tab(p, nb=v.get_parent(), switch=False))
        view.connect("context-menu", self._show_context_menu)
        view.connect("drop-uris", lambda v, uris, dest, action: self.handle_drop(uris, dest, action))
        view.connect("focused", self._on_view_focused)
        label = self._tab_label(view)
        idx = nb.insert_page(view, label, nb.get_current_page() + 1 if nb.get_n_pages() else -1)
        nb.set_tab_reorderable(view, True)
        nb.set_tab_detachable(view, True)
        view.show()
        if switch:
            nb.set_current_page(idx)
            self.active_nb = nb
            view.grab_focus_view()
        self._update_tabs()
        return view

    def _tab_label(self, view):
        box = Gtk.Box(spacing=6)
        label = Gtk.Label()
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(22)
        self._set_tab_text(label, view.path)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_focus_on_click(False)
        close.connect("clicked", lambda b: self.close_tab(view))
        ev = Gtk.EventBox()
        ev.set_visible_window(False)
        ev.add(label)
        ev.connect("button-press-event",
                   lambda w, e: (self.close_tab(view), True)[1] if e.button == 2 else False)
        box.pack_start(ev, True, True, 0)
        box.pack_start(close, False, False, 0)
        box.show_all()
        view.tab_label = label
        return box

    def _set_tab_text(self, label, path):
        text = utils.display_name_for_path(path)
        label.set_text(text)
        # Sem isso o GTK encolhe o rótulo da aba até sobrar só "…".
        label.set_width_chars(min(len(text), 22))
        label.set_tooltip_text(path)

    def close_tab(self, view):
        if view is None:
            return
        nb = view.get_parent()
        if nb is None:
            return
        total = sum(n.get_n_pages() for n in self.notebooks)
        if total <= 1:
            self.close()
            return
        view.destroy_view()
        nb.remove_page(nb.page_num(view))
        view.destroy()
        if nb.get_n_pages() == 0:
            if nb is self.notebooks[1]:
                self.cfg.set("dual_pane", False)
            else:
                # Painel da esquerda esvaziou: o da direita passa a ser o único.
                other = self.notebooks[1]
                while other.get_n_pages():
                    page = other.get_nth_page(0)
                    lab = other.get_tab_label(page)
                    other.detach_tab(page)
                    nb.append_page(page, lab)
                    nb.set_tab_reorderable(page, True)
                    nb.set_tab_detachable(page, True)
                self.cfg.set("dual_pane", False)
            self.active_nb = self.notebooks[0]
        self._refresh_header()

    def _cycle_tab(self, step):
        nb = self.active_nb
        n = nb.get_n_pages()
        if n > 1:
            nb.set_current_page((nb.get_current_page() + step) % n)

    def _on_switch_page(self, nb, page, idx):
        self.active_nb = nb
        GLib.idle_add(self._refresh_header)

    def _on_page_removed(self, nb, child, idx):
        self._update_tabs()

    def _update_tabs(self):
        always = self.cfg["always_show_tabs"]
        for nb in self.notebooks:
            nb.set_show_tabs(always or nb.get_n_pages() > 1)
            nb.set_tab_pos(self._tab_pos())

    # ============================================================= eventos da view
    def _on_view_focused(self, view):
        nb = view.get_parent()
        if nb is not None and nb is not self.active_nb:
            self.active_nb = nb
            self._refresh_header()

    def _on_view_location(self, view, path):
        if getattr(view, "tab_label", None) is not None:
            self._set_tab_text(view.tab_label, path)
            nb = view.get_parent()
            if nb is not None:
                nb.set_menu_label_text(view, utils.display_name_for_path(path))
        if view is self.current_view():
            if self.searchbar.get_search_mode():
                self._close_search()
            self._refresh_header()

    def _on_view_selection(self, view):
        if view is self.current_view():
            self._update_status()
            self._update_actions()

    def _on_view_items(self, view):
        if view is self.current_view():
            self._update_status()

    def _refresh_header(self):
        view = self.current_view()
        if view is None:
            return False
        self.pathbar.set_path(view.path)
        title = utils.display_name_for_path(view.path)
        self.set_title("%s — %s" % (title, APP_NAME))
        self.sidebar.highlight(view.path)
        self.trash_bar.set_visible(utils.is_trash(view.path))
        if self.trash_bar.get_visible():
            self.trash_bar.show_all()
        dual = self.cfg["dual_pane"]
        for nb in self.notebooks:
            ctx = nb.get_style_context()
            if dual and nb is not self.active_nb:
                ctx.add_class("explora-inactive-pane")
            else:
                ctx.remove_class("explora-inactive-pane")
        self._update_view_button()
        self._update_status()
        self._update_actions()
        return False

    def _update_view_button(self):
        view = self.current_view() if hasattr(self, "notebooks") else None
        if self.view_button is None or view is None:
            return
        icon = "view-list-symbolic" if view.view_mode == "grid" else "view-grid-symbolic"
        self.view_button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        self.view_button.set_tooltip_text(self._tooltip(
            "Ver em lista" if view.view_mode == "grid" else "Ver em grade", "win.toggle-view"))

    def _update_status(self):
        view = self.current_view()
        if view is None:
            return
        units = self.cfg["size_units"]
        sel = view.get_selected_info()
        if sel:
            files_size = sum(s for p, d, s, c in sel if not d and s > 0)
            n_dirs = sum(1 for p, d, s, c in sel if d)
            if len(sel) == 1:
                text = "“%s” selecionado" % os.path.basename(sel[0][0])
                if not sel[0][1]:
                    text += " (%s)" % utils.human_size(files_size, units)
            else:
                text = "%d itens selecionados" % len(sel)
                if files_size:
                    text += " (%s em arquivos)" % utils.human_size(files_size, units)
                if n_dirs:
                    text += ", %d pastas" % n_dirs
        else:
            dirs, files = view.count_items()
            total = dirs + files
            text = "%d %s" % (total, "item" if total == 1 else "itens")
            if total:
                text += " (%d %s, %d %s)" % (dirs, "pasta" if dirs == 1 else "pastas",
                                            files, "arquivo" if files == 1 else "arquivos")
            if view.search_mode:
                text = "Resultados da pesquisa: " + text
        self.status_left.set_text(text)
        gfile = Gio.File.new_for_path(view.path)
        gfile.query_filesystem_info_async("filesystem::free", GLib.PRIORITY_DEFAULT, None,
                                          self._on_fs_info, view.path)

    def _on_fs_info(self, gfile, result, path):
        try:
            info = gfile.query_filesystem_info_finish(result)
            free = info.get_attribute_uint64("filesystem::free")
            view = self.current_view()
            if view is not None and view.path == path:
                self.status_right.set_text("Espaço livre: %s" % utils.human_size(free, self.cfg["size_units"]))
        except GLib.Error:
            self.status_right.set_text("")

    # ============================================================== navegação
    def _on_pathbar_navigate(self, bar, path):
        view = self.current_view()
        if not path:
            view.grab_focus_view()
            return
        if os.path.isdir(path):
            view.load(path)
            view.grab_focus_view()
        elif os.path.exists(path):
            view.load(os.path.dirname(path), select=[path])
            view.grab_focus_view()
        else:
            dialogs.error(self, "Local não encontrado", path)

    def _on_sidebar_open(self, sidebar, path, new_tab):
        if new_tab:
            self.new_tab(path)
        else:
            view = self.current_view()
            view.load(path)
            view.grab_focus_view()

    def open_paths(self, view, paths):
        dirs = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if not os.path.isdir(p)]
        if len(dirs) == 1 and not files:
            if self.searchbar.get_search_mode():
                self.searchbar.set_search_mode(False)
            view.load(dirs[0])
        else:
            for d in dirs:
                self.new_tab(d, nb=view.get_parent(), switch=False)
        for f in files[:20]:
            self.launch_file(f)

    def launch_file(self, path):
        gfile = Gio.File.new_for_path(path)
        try:
            info = gfile.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
            ctype = info.get_content_type() or ""
        except GLib.Error as exc:
            dialogs.error(self, "Não foi possível abrir", exc.message)
            return
        executable = os.access(path, os.X_OK)
        ctx = self.get_display().get_app_launch_context()
        if ctype == "application/x-desktop":
            app = Gio.DesktopAppInfo.new_from_filename(path)
            if app and dialogs.confirm(self, "Executar “%s”?" % app.get_name(),
                                       "Este é um atalho de aplicativo.", "Executar"):
                app.launch([], ctx)
            return
        if executable and (ctype in EXEC_TYPES or ctype in SCRIPT_TYPES):
            choice = self._ask_run(path, ctype in SCRIPT_TYPES)
            if choice == "run":
                try:
                    subprocess.Popen([path], cwd=os.path.dirname(path), start_new_session=True)
                except OSError as exc:
                    dialogs.error(self, "Não foi possível executar", str(exc))
                return
            if choice != "open":
                return
        app = Gio.AppInfo.get_default_for_type(ctype, False) if ctype else None
        if app is None:
            dialogs.open_with(self, path)
            return
        try:
            app.launch([gfile], ctx)
        except GLib.Error as exc:
            dialogs.error(self, "Não foi possível abrir “%s”" % os.path.basename(path), exc.message)

    def _ask_run(self, path, is_script):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.NONE,
                                text="Executar “%s”?" % os.path.basename(path))
        dlg.format_secondary_text("Este arquivo é um programa executável. Só execute se confiar na origem.")
        dlg.add_button("Cancelar", 0)
        if is_script:
            dlg.add_button("Abrir no editor", 1)
        dlg.add_button("Executar", 2)
        resp = dlg.run()
        dlg.destroy()
        return {1: "open", 2: "run"}.get(resp, "cancel")

    def _open_selected_in_tabs(self):
        view = self.current_view()
        for p in view.get_selected_paths():
            if os.path.isdir(p):
                self.new_tab(p, switch=False)

    def _open_with(self):
        sel = self.current_view().get_selected_paths()
        if sel:
            dialogs.open_with(self, sel[0])

    def _open_item_location(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        if sel:
            self.searchbar.set_search_mode(False)
            view.load(os.path.dirname(sel[0]), select=[sel[0]])

    def _set_view_mode(self, mode):
        view = self.current_view()
        view.set_view_mode(mode)
        self.cfg.set("default_view", mode, notify=False)
        self._update_view_button()
        view.grab_focus_view()

    def _zoom(self, step):
        view = self.current_view()
        key, sizes = ("list_icon_size", LIST_SIZES) if view.view_mode == "list" else ("grid_icon_size", GRID_SIZES)
        current = int(self.cfg[key])
        idx = min(range(len(sizes)), key=lambda i: abs(sizes[i] - current))
        idx = max(0, min(len(sizes) - 1, idx + step))
        if sizes[idx] != current:
            self.cfg.set(key, sizes[idx])
            if key == "grid_icon_size":
                self.cfg.set("grid_item_width", max(90, sizes[idx] + 46))

    def _switch_pane(self):
        if not self.cfg["dual_pane"]:
            return
        other = self.notebooks[1] if self.active_nb is self.notebooks[0] else self.notebooks[0]
        view = self._view_of(other)
        if view is not None:
            self.active_nb = other
            view.grab_focus_view()
            self._refresh_header()

    def _set_dual(self, enabled):
        nb2 = self.notebooks[1]
        if enabled:
            if nb2.get_n_pages() == 0:
                self.new_tab(self.current_view().path, nb=nb2, switch=False)
            nb2.show()
            GLib.idle_add(self._center_panes)
        else:
            nb2.hide()
            self.active_nb = self.notebooks[0]
        self._refresh_header()

    def _center_panes(self):
        if self.panes.get_orientation() == Gtk.Orientation.HORIZONTAL:
            size = self.panes.get_allocated_width()
        else:
            size = self.panes.get_allocated_height()
        if size > 10:
            self.panes.set_position(size // 2)
        return False

    # ============================================================== pesquisa
    def _toggle_search(self):
        active = self.searchbar.get_search_mode()
        if active and not self.search_entry.has_focus():
            self.search_entry.grab_focus()
            return
        self.searchbar.set_search_mode(not active)

    def _on_search_mode(self, bar, pspec):
        if bar.get_search_mode():
            self.search_entry.grab_focus()
        else:
            self.search_entry.set_text("")
            view = self.current_view()
            if view is not None:
                view.exit_search()
                view.grab_focus_view()

    def _close_search(self):
        self.searchbar.set_search_mode(False)

    def _on_search_changed(self, *args):
        view = self.current_view()
        text = self.search_entry.get_text()
        if self.search_recursive.get_active():
            self.search_entry.set_placeholder_text("Pesquisar nesta pasta e subpastas…")
            if view.filter_text and not view.search_mode:
                view.set_filter_text("")
            if len(text.strip()) >= 2:
                view.search_recursive(text)
            elif view.search_mode:
                view.exit_search()
        else:
            self.search_entry.set_placeholder_text("Filtrar nesta pasta…")
            if view.search_mode:
                view.exit_search()
            view.set_filter_text(text)
        self._update_status()

    def _on_search_activate(self, entry):
        view = self.current_view()
        view.grab_focus_view()
        # Enter abre direto quando sobra um único resultado.
        if len(view.store) == 1:
            it = view.store.get_iter_first()
            self.open_paths(view, [view.store.get_value(it, 1)])

    # ======================================================= área de transferência
    def _to_clipboard(self, mode):
        paths = self.current_view().get_selected_paths()
        if not paths:
            return
        self.app.set_clipboard(mode, paths)
        text = "\n".join(paths)
        self.app.clipboard_text = text
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        n = len(paths)
        verb = "copiado(s)" if mode == "copy" else "recortado(s)"
        self.status_left.set_text("%d %s %s — cole com %s" % (
            n, "item" if n == 1 else "itens", verb, self._accel_label("win.paste")))

    def _accel_label(self, action):
        accel = self.cfg["keybindings"].get(action, "")
        key, mods = Gtk.accelerator_parse(accel) if accel else (0, 0)
        return Gtk.accelerator_get_label(key, mods) if key else "o menu"

    def _copy_path(self):
        paths = self.current_view().get_selected_paths() or [self.current_view().path]
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text("\n".join(paths), -1)
        self.status_left.set_text("Caminho copiado")

    def _read_clipboard(self):
        """Usa a cópia interna; se outro programa copiou depois, lê do sistema."""
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = clip.wait_for_text()
        if self.app.clipboard_paths and (text is None or text == self.app.clipboard_text):
            return self.app.clipboard_mode, list(self.app.clipboard_paths)
        # Arquivos copiados no Nautilus / Nemo
        for target in ("x-special/gnome-copied-files", "x-special/mate-copied-files"):
            data = clip.wait_for_contents(Gdk.Atom.intern(target, False))
            if data is not None and data.get_data():
                lines = data.get_data().decode("utf-8", "replace").splitlines()
                if lines:
                    mode = "cut" if lines[0].strip() == "cut" else "copy"
                    paths = [Gio.File.new_for_uri(u).get_path() for u in lines[1:] if u.strip()]
                    paths = [p for p in paths if p and os.path.lexists(p)]
                    if paths:
                        return mode, paths
        uris = clip.wait_for_uris()
        if uris:
            paths = [Gio.File.new_for_uri(u).get_path() for u in uris]
            paths = [p for p in paths if p and os.path.lexists(p)]
            if paths:
                return "copy", paths
        if text:
            paths = [l.strip() for l in text.splitlines() if l.strip()]
            if paths and all(os.path.isabs(p) and os.path.lexists(p) for p in paths):
                return "copy", paths
        return None, []

    def _paste(self, dest=None):
        mode, paths = self._read_clipboard()
        if not paths:
            self.status_left.set_text("Nada para colar")
            return
        view = self.current_view()
        dest = dest or view.path
        if view.search_mode and dest == view.path:
            dialogs.error(self, "Saia da pesquisa para colar", "Abra a pasta de destino antes de colar.")
            return
        self.transfer(paths, dest, "move" if mode == "cut" else "copy")
        if mode == "cut":
            self.app.set_clipboard(None, [])

    def _paste_into(self):
        sel = self.current_view().get_selected_paths()
        if len(sel) == 1 and os.path.isdir(sel[0]):
            self._paste(sel[0])

    # ================================================================ transferências
    def transfer(self, sources, dest, mode):
        plan = []
        decision = None
        targets = []
        sources = [s for s in sources if os.path.lexists(s)]
        conflicts_left = sum(1 for s in sources if os.path.lexists(os.path.join(dest, os.path.basename(s)))
                             and os.path.realpath(os.path.dirname(s)) != os.path.realpath(dest))
        for src in sources:
            name = os.path.basename(src.rstrip(os.sep))
            if os.path.isdir(src) and not os.path.islink(src) and utils.is_inside(dest, src):
                dialogs.error(self, "Não é possível %s “%s” para dentro dela mesma." % (
                    "copiar" if mode == "copy" else "mover", name))
                continue
            if os.path.realpath(os.path.dirname(src)) == os.path.realpath(dest):
                if mode == "move":
                    continue
                new = os.path.join(dest, utils.unique_name(dest, name))
                plan.append((src, new, False))
                targets.append(new)
                continue
            dst = os.path.join(dest, name)
            if os.path.lexists(dst):
                conflicts_left -= 1
                choice = decision
                if choice is None:
                    choice, apply_all = dialogs.ask_conflict(
                        self, name, os.path.isdir(src), os.path.isdir(dst), conflicts_left)
                    if apply_all:
                        decision = choice
                if choice == "cancel":
                    return
                if choice == "skip":
                    continue
                if choice == "keep":
                    dst = os.path.join(dest, utils.unique_name(dest, name))
                    plan.append((src, dst, False))
                else:
                    plan.append((src, dst, True))
            else:
                plan.append((src, dst, False))
            targets.append(dst)
        if not plan:
            return

        def done(task):
            self._select_in_views(dest, targets)
            self._report_errors(task)

        self.run_task(fileops.transfer_task(plan, mode, done))

    def handle_drop(self, uris, dest, action):
        paths = []
        for u in uris:
            p = Gio.File.new_for_uri(u).get_path()
            if p:
                paths.append(p)
        paths = [p for p in paths if os.path.realpath(p) != os.path.realpath(dest)]
        if not paths:
            return
        if action == int(Gdk.DragAction.LINK):
            for p in paths:
                target = os.path.join(dest, utils.unique_name(dest, os.path.basename(p), " (atalho)"))
                try:
                    os.symlink(p, target)
                except OSError as exc:
                    dialogs.error(self, "Não foi possível criar o atalho", str(exc))
            return
        mods = Gdk.Keymap.get_for_display(self.get_display()).get_modifier_state()
        if mods & Gdk.ModifierType.CONTROL_MASK:
            mode = "copy"
        elif mods & Gdk.ModifierType.SHIFT_MASK:
            mode = "move"
        else:
            # Padrão dos gerenciadores: mesmo disco move, disco diferente copia.
            try:
                same = os.stat(paths[0]).st_dev == os.stat(dest).st_dev
            except OSError:
                same = False
            mode = "move" if same else "copy"
        self.transfer(paths, dest, mode)

    def _select_in_views(self, dest, targets):
        for view in self.all_views():
            if view.path == dest and not view.search_mode:
                view.pending_select = set(targets)
                view._select_pending()

    def _report_errors(self, task):
        if task.errors:
            dialogs.error(self, "%s: alguns itens falharam" % task.label, "\n".join(task.errors[:30]))

    def run_task(self, task):
        row = Gtk.Box(spacing=8)
        label = Gtk.Label(label=task.label + "…", xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        label.set_width_chars(30)
        bar = Gtk.ProgressBar()
        bar.set_hexpand(True)
        bar.set_valign(Gtk.Align.CENTER)
        cancel = Gtk.Button.new_from_icon_name("process-stop-symbolic", Gtk.IconSize.MENU)
        cancel.set_tooltip_text("Cancelar")
        cancel.connect("clicked", lambda b: task.cancel())
        row.pack_start(label, False, False, 0)
        row.pack_start(bar, True, True, 0)
        row.pack_start(cancel, False, False, 0)
        state = {"finished": False}

        def update(t):
            if t.total:
                bar.set_fraction(t.fraction)
            else:
                bar.pulse()
            if t.current:
                label.set_text("%s: %s" % (t.label, t.current))

        def show():
            if not state["finished"]:
                self.progress_box.pack_start(row, False, False, 0)
                row.show_all()
                self.progress_box.show()
            return False

        original_done = task.on_done

        def finished(t):
            state["finished"] = True
            if row.get_parent() is not None:
                self.progress_box.remove(row)
            if not self.progress_box.get_children():
                self.progress_box.hide()
            if original_done:
                original_done(t)
            for view in self.all_views():
                if not view.search_mode and view.monitor is None:
                    view.reload()

        task.on_done = finished
        task.connect(update)
        GLib.timeout_add(300, show)
        task.start()

    # ================================================================ operações
    def _selected_or_warn(self):
        sel = self.current_view().get_selected_paths()
        return sel

    def _new_folder(self):
        view = self.current_view()
        name = dialogs.ask_name(self, "Nova pasta", "Nome da pasta:",
                                utils.unique_name(view.path, "Nova pasta", " "), "Criar",
                                select_base=False, validate_dir=view.path)
        if not name:
            return
        path = os.path.join(view.path, name)
        try:
            os.mkdir(path)
        except OSError as exc:
            dialogs.error(self, "Não foi possível criar a pasta", exc.strerror or str(exc))
            return
        view.select_paths([path])

    def _new_file(self, template=None):
        view = self.current_view()
        initial = os.path.basename(template) if template else "Novo documento.txt"
        name = dialogs.ask_name(self, "Novo arquivo", "Nome do arquivo:",
                                utils.unique_name(view.path, initial, " "), "Criar",
                                validate_dir=view.path)
        if not name:
            return
        path = os.path.join(view.path, name)
        try:
            if template:
                with open(template, "rb") as src, open(path, "xb") as dst:
                    dst.write(src.read())
            else:
                with open(path, "x"):
                    pass
        except OSError as exc:
            dialogs.error(self, "Não foi possível criar o arquivo", exc.strerror or str(exc))
            return
        view.select_paths([path])

    def _rename(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        if len(sel) != 1:
            return
        old = sel[0]
        directory, name = os.path.dirname(old), os.path.basename(old)
        new_name = dialogs.ask_name(self, "Renomear", "Novo nome:", name, "Renomear",
                                    validate_dir=directory)
        if not new_name or new_name == name:
            return
        new = os.path.join(directory, new_name)
        if os.path.lexists(new) and new_name.lower() != name.lower():
            dialogs.error(self, "Já existe um item chamado “%s”" % new_name)
            return
        try:
            os.rename(old, new)
        except OSError as exc:
            dialogs.error(self, "Não foi possível renomear", exc.strerror or str(exc))
            return
        if view.search_mode:
            view.search_recursive(view.filter_text)
        else:
            view.select_paths([new])

    def _trash(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        if not sel:
            return
        if all(utils.is_trash(os.path.dirname(p)) for p in sel):
            self._delete()
            return
        if self.cfg["confirm_trash"]:
            what = "“%s”" % os.path.basename(sel[0]) if len(sel) == 1 else "%d itens" % len(sel)
            if not dialogs.confirm(self, "Mover %s para a lixeira?" % what,
                                   "Você pode restaurar depois pela Lixeira.", "Mover"):
                return
        self.run_task(fileops.trash_task(sel, self._after_trash))

    def _after_trash(self, task):
        if task.errors:
            dialogs.error(self, "Alguns itens não foram para a lixeira",
                          "\n".join(task.errors[:30]) +
                          "\n\nDica: unidades externas ou de rede podem não ter lixeira; "
                          "use “Excluir permanentemente”.")
        self.sidebar.queue_rebuild()

    def _delete(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        if not sel:
            return
        if self.cfg["confirm_delete"]:
            what = "“%s”" % os.path.basename(sel[0]) if len(sel) == 1 else "%d itens" % len(sel)
            if not dialogs.confirm(self, "Excluir %s permanentemente?" % what,
                                   "Esta ação não pode ser desfeita.", "Excluir", destructive=True):
                return
        self.run_task(fileops.delete_task(sel, lambda t: (self._report_errors(t), self.sidebar.queue_rebuild())))

    def _restore(self):
        sel = self.current_view().get_selected_paths()
        if sel:
            self.run_task(fileops.restore_task(sel, lambda t: (self._report_errors(t), self.sidebar.queue_rebuild())))

    def _empty_trash(self):
        if utils.trash_count() == 0:
            self.status_left.set_text("A lixeira já está vazia")
            return
        if dialogs.confirm(self, "Esvaziar a lixeira?",
                           "Todos os %d itens serão excluídos permanentemente." % utils.trash_count(),
                           "Esvaziar", destructive=True):
            self.run_task(fileops.empty_trash_task(lambda t: (self._report_errors(t), self.sidebar.queue_rebuild())))

    def _on_trash_bar(self, bar, response):
        if response == 1:
            self._restore()
        elif response == 2:
            self._empty_trash()

    def _compress(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        if not sel:
            return
        base = utils.split_ext(os.path.basename(sel[0]))[0] if len(sel) == 1 else "Arquivos"
        directory = os.path.dirname(sel[0])
        name = dialogs.ask_name(self, "Compactar",
                                "Nome do arquivo compactado (.zip, .tar.gz, .tar.xz ou .tar):",
                                utils.unique_name(directory, base + ".zip"), "Compactar",
                                validate_dir=directory)
        if not name:
            return
        if not name.lower().endswith((".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar")):
            name += ".zip"
        target = os.path.join(directory, name)
        self.run_task(fileops.compress_task(sel, target, lambda t: (
            self._report_errors(t), self._select_in_views(directory, [target]))))

    def _extract(self):
        view = self.current_view()
        archives = [p for p in view.get_selected_paths() if utils.is_archive(p)]
        if archives:
            dest = os.path.dirname(archives[0])
            self.run_task(fileops.extract_task(archives, dest, self._report_errors))

    def _open_terminal(self, path=None):
        view = self.current_view()
        path = path or view.path
        sel = view.get_selected_paths()
        if len(sel) == 1 and os.path.isdir(sel[0]) and path == view.path:
            path = sel[0]
        for cmd in (self.cfg["terminal_command"], "x-terminal-emulator", "gnome-terminal", "xterm"):
            if not cmd:
                continue
            try:
                subprocess.Popen(shlex.split(cmd), cwd=path, start_new_session=True)
                return
            except OSError:
                continue
        dialogs.error(self, "Nenhum terminal encontrado",
                      "Configure o comando do terminal em Preferências → Avançado.")

    def _properties(self):
        view = self.current_view()
        sel = view.get_selected_paths() or [view.path]
        dialogs.PropertiesDialog(self, sel, self.cfg).present()

    def _bookmark(self):
        view = self.current_view()
        sel = view.get_selected_paths()
        target = sel[0] if len(sel) == 1 and os.path.isdir(sel[0]) else view.path
        if utils.add_bookmark(target):
            self.status_left.set_text("“%s” adicionado aos favoritos" % utils.display_name_for_path(target))
        else:
            self.status_left.set_text("Já está nos favoritos")
        self.sidebar.rebuild()

    def _preferences(self):
        from .preferences import PreferencesWindow
        if getattr(self.app, "prefs_window", None) is not None:
            self.app.prefs_window.present()
            return
        win = PreferencesWindow(self.app, self)
        self.app.prefs_window = win
        win.connect("destroy", lambda w: setattr(self.app, "prefs_window", None))
        win.present()

    def _about(self):
        from .config import VERSION
        dlg = Gtk.AboutDialog(transient_for=self, modal=True)
        dlg.set_program_name(APP_NAME)
        dlg.set_version(VERSION)
        dlg.set_logo_icon_name("system-file-manager")
        dlg.set_comments("Gerenciador de arquivos para Linux, feito para ser personalizado.")
        dlg.set_license_type(Gtk.License.MIT_X11)
        dlg.run()
        dlg.destroy()

    # ========================================================= ações personalizadas
    def _custom_actions_for(self, sel_info, background):
        result = []
        for a in self.cfg["custom_actions"]:
            if not a.get("enabled", True) or not a.get("command"):
                continue
            applies = a.get("applies", "items")
            if background:
                if applies not in ("background", "all"):
                    continue
            else:
                if applies == "background" or not sel_info:
                    continue
                if applies == "files" and any(d for _, d, _, _ in sel_info):
                    continue
                if applies == "folders" and not all(d for _, d, _, _ in sel_info):
                    continue
                exts = [e.strip().lower().lstrip(".") for e in a.get("extensions", "").split(",") if e.strip()]
                if exts and not all(any(p.lower().endswith("." + e) for e in exts) for p, _, _, _ in sel_info):
                    continue
            result.append(a)
        return result

    def run_custom_action(self, action, paths):
        view = self.current_view()
        q = shlex.quote
        targets = paths or [view.path]
        cwd = os.path.dirname(targets[0]) if paths else view.path
        values = {
            "%f": q(targets[0]),
            "%F": " ".join(q(p) for p in targets),
            "%n": q(os.path.basename(targets[0])),
            "%N": " ".join(q(os.path.basename(p)) for p in targets),
            "%d": q(view.path),
            "%%": "%",
        }
        command = re.sub(r"%[fFnNd%]", lambda m: values[m.group(0)], action["command"])
        output = action.get("output", "none")
        try:
            if output == "terminal":
                term = shlex.split(self.cfg["terminal_command"] or "x-terminal-emulator")
                script = command + '; echo; read -n1 -r -p "Pressione uma tecla para fechar…"'
                subprocess.Popen(term + ["-e", "bash", "-c", script], cwd=cwd, start_new_session=True)
            elif output == "dialog":
                def work():
                    try:
                        res = subprocess.run(command, shell=True, cwd=cwd, capture_output=True,
                                             text=True, timeout=600)
                        text = res.stdout + (("\n" + res.stderr) if res.stderr else "")
                        if res.returncode:
                            text += "\n[código de saída %d]" % res.returncode
                    except subprocess.TimeoutExpired:
                        text = "Tempo esgotado (10 minutos)."
                    GLib.idle_add(lambda: dialogs.show_output(self, action["name"], text.strip() or "(sem saída)"))
                threading.Thread(target=work, daemon=True).start()
            else:
                subprocess.Popen(command, shell=True, cwd=cwd, start_new_session=True)
        except OSError as exc:
            dialogs.error(self, "Falha ao executar “%s”" % action["name"], str(exc))

    # ============================================================= menu de contexto
    def _menu_item(self, menu, label, action=None, callback=None, sensitive=True, icon=None):
        item = Gtk.MenuItem.new_with_label(label)
        if action:
            accel = self.cfg["keybindings"].get("win." + action, "")
            if accel:
                key, mods = Gtk.accelerator_parse(accel)
                if key:
                    item.get_child().set_accel(key, mods)
            act = self.lookup_action(action)
            item.connect("activate", lambda i: act.activate(None))
            sensitive = sensitive and act.get_enabled()
        elif callback:
            item.connect("activate", lambda i: callback())
        item.set_sensitive(sensitive)
        menu.append(item)
        return item

    def _show_context_menu(self, view, event, on_item):
        nb = view.get_parent()
        if nb is not None:
            self.active_nb = nb
        self._refresh_header()
        menu = Gtk.Menu()
        menu.get_style_context().add_class("explora-menu")
        sep = lambda: menu.append(Gtk.SeparatorMenuItem())
        sel_info = view.get_selected_info()
        sel = [p for p, _, _, _ in sel_info]
        in_trash = utils.is_trash(view.path)
        if on_item and sel:
            single = len(sel) == 1
            single_dir = single and sel_info[0][1]
            self._menu_item(menu, "Abrir", "open")
            if any(d for _, d, _, _ in sel_info):
                self._menu_item(menu, "Abrir em nova aba", "open-new-tab")
            if single and not single_dir:
                self._menu_item(menu, "Abrir com outro aplicativo…", "open-with")
            if view.search_mode:
                self._menu_item(menu, "Abrir local do item", "open-location")
            if single_dir:
                self._menu_item(menu, "Abrir terminal aqui", callback=lambda: self._open_terminal(sel[0]))
            sep()
            self._menu_item(menu, "Recortar", "cut")
            self._menu_item(menu, "Copiar", "copy")
            self._menu_item(menu, "Copiar caminho", "copy-path")
            if single_dir:
                self._menu_item(menu, "Colar dentro da pasta", "paste-into")
            sep()
            if single:
                self._menu_item(menu, "Renomear…", "rename")
            if self.cfg["show_archive_actions"] and not in_trash:
                self._menu_item(menu, "Compactar…", "compress")
                if any(utils.is_archive(p) for p in sel):
                    self._menu_item(menu, "Extrair aqui", "extract")
            if single_dir:
                self._menu_item(menu, "Adicionar aos favoritos", "bookmark")
            sep()
            if in_trash:
                self._menu_item(menu, "Restaurar", "restore")
            else:
                self._menu_item(menu, "Mover para a lixeira", "trash")
            self._menu_item(menu, "Excluir permanentemente", "delete")
            custom = self._custom_actions_for(sel_info, False)
        else:
            self._menu_item(menu, "Nova pasta…", "new-folder")
            self._menu_item(menu, "Novo arquivo vazio…", "new-file")
            tdir = utils.templates_dir()
            if tdir:
                try:
                    templates = sorted(f for f in os.listdir(tdir) if not f.startswith("."))
                except OSError:
                    templates = []
                if templates:
                    sub = Gtk.Menu()
                    for t in templates[:40]:
                        full = os.path.join(tdir, t)
                        if os.path.isfile(full):
                            it = Gtk.MenuItem.new_with_label(t)
                            it.connect("activate", lambda i, f=full: self._new_file(f))
                            sub.append(it)
                    parent = Gtk.MenuItem.new_with_label("Novo a partir de modelo")
                    parent.set_submenu(sub)
                    menu.append(parent)
            self._menu_item(menu, "Colar", "paste")
            sep()
            self._menu_item(menu, "Selecionar tudo", "select-all")
            hidden = Gtk.CheckMenuItem.new_with_label("Mostrar arquivos ocultos")
            hidden.set_active(self.cfg["show_hidden"])
            hidden.connect("toggled", lambda i: self.cfg.set("show_hidden", i.get_active()))
            menu.append(hidden)
            sort_item = Gtk.MenuItem.new_with_label("Ordenar por")
            sort_menu = Gtk.Menu()
            group = None
            for key, label in SORT_LABELS:
                r = Gtk.RadioMenuItem.new_with_label_from_widget(group, label)
                group = group or r
                r.set_active(self.cfg["sort_by"] == key)
                r.connect("toggled", lambda i, k=key: i.get_active() and self.cfg.set("sort_by", k))
                sort_menu.append(r)
            sort_menu.append(Gtk.SeparatorMenuItem())
            desc = Gtk.CheckMenuItem.new_with_label("Ordem decrescente")
            desc.set_active(self.cfg["sort_desc"])
            desc.connect("toggled", lambda i: self.cfg.set("sort_desc", i.get_active()))
            sort_menu.append(desc)
            sort_item.set_submenu(sort_menu)
            menu.append(sort_item)
            sep()
            self._menu_item(menu, "Abrir terminal aqui", "terminal")
            self._menu_item(menu, "Adicionar aos favoritos", "bookmark")
            if in_trash:
                self._menu_item(menu, "Esvaziar lixeira", "empty-trash")
            custom = self._custom_actions_for([], True)
        if custom:
            sep()
            for a in custom:
                item = Gtk.MenuItem.new_with_label(a["name"])
                item.connect("activate", lambda i, a=a: self.run_custom_action(a, sel if on_item else []))
                menu.append(item)
        sep()
        self._menu_item(menu, "Propriedades", "properties")
        menu.show_all()
        menu.attach_to_widget(view, None)
        if event is not None:
            menu.popup_at_pointer(event)
        else:
            menu.popup_at_widget(view.active_widget(), Gdk.Gravity.CENTER, Gdk.Gravity.NORTH_WEST, None)

    # =============================================================== configuração
    def _on_config_changed(self, key):
        for view in self.all_views():
            view.apply_config(key)
            if key in (None, "show_hidden"):
                view.set_show_hidden(self.cfg["show_hidden"])
        if key in (None, "toolbar", "show_button_labels", "keybindings"):
            self._build_toolbar()
        if key in (None, "show_sidebar", "sidebar_position", "sidebar_width"):
            self._layout_sidebar()
        if key in (None, "sidebar_sections", "sidebar_icon_size"):
            self.sidebar.rebuild()
        if key in (None, "show_statusbar", "tab_position", "always_show_tabs"):
            self._apply_visibility()
        if key in (None, "pathbar_style"):
            self.pathbar.apply_config(key)
        if key in (None, "dual_pane_orientation"):
            self.panes.set_orientation(self._pane_orientation())
            GLib.idle_add(self._center_panes)
        if key in (None, "dual_pane"):
            self._set_dual(self.cfg["dual_pane"])
        self._sync_action_states()
        self._refresh_header()

    def _apply_visibility(self):
        self.statusbar.set_visible(self.cfg["show_statusbar"])
        self.notebooks[1].set_visible(self.cfg["dual_pane"])
        self._update_tabs()

    def _layout_sidebar(self):
        self._ignore_paned = True
        for child in self.main_paned.get_children():
            self.main_paned.remove(child)
        width = int(self.cfg["sidebar_width"])
        if self.cfg["sidebar_position"] == "right":
            self.main_paned.pack1(self.content, True, False)
            self.main_paned.pack2(self.sidebar, False, False)
        else:
            self.main_paned.pack1(self.sidebar, False, False)
            self.main_paned.pack2(self.content, True, False)
        self.sidebar.set_size_request(120, -1)
        self.sidebar.set_visible(self.cfg["show_sidebar"])
        self.content.show_all()
        self._apply_visibility()
        self.trash_bar.set_visible(utils.is_trash(self.current_view().path) if self.current_view() else False)
        self.sidebar.show_all() if self.cfg["show_sidebar"] else self.sidebar.hide()

        def position():
            total = self.main_paned.get_allocated_width()
            if self.cfg["sidebar_position"] == "right" and total > width:
                self.main_paned.set_position(total - width)
            else:
                self.main_paned.set_position(width)
            self._ignore_paned = False
            return False

        GLib.idle_add(position)

    def _on_sidebar_moved(self, paned, pspec):
        if self._ignore_paned or not self.sidebar.get_visible():
            return
        if self._sidebar_save_id:
            GLib.source_remove(self._sidebar_save_id)

        def save():
            self._sidebar_save_id = 0
            pos = paned.get_position()
            width = paned.get_allocated_width() - pos if self.cfg["sidebar_position"] == "right" else pos
            if 100 < width < 800:
                self.cfg.set("sidebar_width", width, notify=False)
            return False

        self._sidebar_save_id = GLib.timeout_add(600, save)

    # ================================================================== janela
    def _on_delete(self, win, event):
        maximized = self.is_maximized()
        self.cfg.data["window_maximized"] = maximized
        if not maximized:
            w, h = self.get_size()
            self.cfg.data["window_width"] = w
            self.cfg.data["window_height"] = h
        self.cfg.save()
        return False

    def _on_destroy(self, win):
        self.cfg.disconnect(self._config_cb)
        for view in list(self.all_views()):
            view.destroy_view()
