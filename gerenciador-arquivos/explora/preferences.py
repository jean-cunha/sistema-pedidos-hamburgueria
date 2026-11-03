"""Janela de preferências. Toda mudança é aplicada na hora e salva."""

import copy
import os

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from . import dialogs, themes
from .config import (ACTION_LABELS, APPLIES_LABELS, CONFIG_DIR, CSS_FILE, DEFAULT_CSS,
                     DEFAULT_KEYBINDINGS, DEFAULT_TOOLBAR, OUTPUT_LABELS, TOOLBAR_BUTTONS)


class Page(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.set_border_width(18)
        self.add(self.box)
        self.grid = None
        self.row = 0

    def header(self, text):
        label = Gtk.Label(xalign=0)
        label.set_markup("<b>%s</b>" % GLib.markup_escape_text(text))
        label.set_margin_top(12 if self.row or self.grid else 0)
        self.box.pack_start(label, False, False, 0)
        self.grid = Gtk.Grid(column_spacing=24, row_spacing=10)
        self.grid.set_margin_start(12)
        self.grid.set_margin_top(4)
        self.box.pack_start(self.grid, False, False, 0)
        self.row = 0

    def row_widget(self, title, widget, subtitle=None):
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label=title, xalign=0)
        t.set_hexpand(True)
        text.pack_start(t, False, False, 0)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=0)
            s.get_style_context().add_class("dim-label")
            s.set_line_wrap(True)
            s.set_max_width_chars(60)
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_scale_new(0.9))
            s.set_attributes(attrs)
            text.pack_start(s, False, False, 0)
        widget.set_halign(Gtk.Align.END)
        widget.set_valign(Gtk.Align.CENTER)
        self.grid.attach(text, 0, self.row, 1, 1)
        self.grid.attach(widget, 1, self.row, 1, 1)
        self.row += 1

    def full(self, widget):
        self.box.pack_start(widget, False, False, 0)


class PreferencesWindow(Gtk.Window):
    def __init__(self, app, parent):
        super().__init__(title="Preferências — Explora")
        self.app = app
        self.cfg = app.cfg
        self.set_transient_for(parent)
        self.set_default_size(860, 620)
        self.get_style_context().add_class("explora-window")

        header = Gtk.HeaderBar(title="Preferências e personalização", show_close_button=True)
        self.set_titlebar(header)

        hbox = Gtk.Box()
        self.add(hbox)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        side = Gtk.StackSidebar()
        side.set_stack(self.stack)
        side.set_size_request(190, -1)
        hbox.pack_start(side, False, False, 0)
        hbox.pack_start(self.stack, True, True, 0)

        self.stack.add_titled(self._appearance(), "appearance", "Aparência")
        self.stack.add_titled(self._view(), "view", "Visualização")
        self.stack.add_titled(self._layout(), "layout", "Layout")
        self.stack.add_titled(self._toolbar(), "toolbar", "Barra de ferramentas")
        self.stack.add_titled(self._shortcuts(), "shortcuts", "Atalhos de teclado")
        self.stack.add_titled(self._actions(), "actions", "Ações personalizadas")
        self.stack.add_titled(self._css(), "css", "CSS personalizado")
        self.stack.add_titled(self._advanced(), "advanced", "Avançado")
        self.show_all()

    # ============================================================ controles
    def switch(self, key, sub=None):
        w = Gtk.Switch()
        value = self.cfg[key][sub] if sub else self.cfg[key]
        w.set_active(bool(value))

        def changed(sw, pspec):
            if sub:
                d = copy.deepcopy(self.cfg[key])
                d[sub] = sw.get_active()
                self.cfg.set(key, d)
            else:
                self.cfg.set(key, sw.get_active())

        w.connect("notify::active", changed)
        return w

    def spin(self, key, lo, hi, step=1):
        w = Gtk.SpinButton.new_with_range(lo, hi, step)
        w.set_value(float(self.cfg[key]))
        w.connect("value-changed", lambda s: self.cfg.set(key, int(s.get_value())))
        return w

    def combo(self, key, options):
        w = Gtk.ComboBoxText()
        for value, label in options:
            w.append(value, label)
        w.set_active_id(str(self.cfg[key]))
        w.connect("changed", lambda c: c.get_active_id() and self.cfg.set(key, c.get_active_id()))
        return w

    def entry(self, key, width=24, delay=500):
        w = Gtk.Entry(text=str(self.cfg[key]))
        w.set_width_chars(width)
        state = {"id": 0}

        def changed(e):
            if state["id"]:
                GLib.source_remove(state["id"])

            def commit():
                state["id"] = 0
                self.cfg.set(key, e.get_text())
                return False

            state["id"] = GLib.timeout_add(delay, commit)

        w.connect("changed", changed)
        return w

    # ============================================================ páginas
    def _appearance(self):
        p = Page()
        p.header("Tema")
        options = [(k, themes.theme_label(k)) for k in themes.THEMES]
        p.row_widget("Tema de cores", self.combo("theme", options),
                     "“Sistema” segue o tema do Zorin. Os demais são aplicados só ao Explora.")

        box = Gtk.Box(spacing=6)
        color = Gtk.ColorButton()
        color.set_use_alpha(False)
        rgba = Gdk.RGBA()
        if self.cfg["accent_color"] and rgba.parse(self.cfg["accent_color"]):
            color.set_rgba(rgba)
        else:
            rgba.parse("#15a6f0")
            color.set_rgba(rgba)

        def color_set(btn):
            c = btn.get_rgba()
            self.cfg.set("accent_color", "#%02x%02x%02x" % (int(c.red * 255), int(c.green * 255), int(c.blue * 255)))

        color.connect("color-set", color_set)
        reset = Gtk.Button(label="Usar a do tema")
        reset.connect("clicked", lambda b: self.cfg.set("accent_color", ""))
        box.pack_start(color, False, False, 0)
        box.pack_start(reset, False, False, 0)
        p.row_widget("Cor de destaque", box, "Seleção, aba ativa, barra de progresso e menus.")

        fbox = Gtk.Box(spacing=6)
        font = Gtk.FontButton()
        if self.cfg["font"]:
            font.set_font(self.cfg["font"])
        font.connect("font-set", lambda b: self.cfg.set("font", b.get_font()))
        freset = Gtk.Button(label="Fonte do sistema")
        freset.connect("clicked", lambda b: self.cfg.set("font", ""))
        fbox.pack_start(font, False, False, 0)
        fbox.pack_start(freset, False, False, 0)
        p.row_widget("Fonte", fbox)
        p.row_widget("Arredondamento dos cantos (px)", self.spin("corner_radius", 0, 24))
        p.row_widget("Linhas zebradas na lista", self.switch("zebra_rows"))

        p.header("Fundo da área de arquivos")
        bbox = Gtk.Box(spacing=6)
        chooser = Gtk.FileChooserButton(title="Escolha uma imagem", action=Gtk.FileChooserAction.OPEN)
        flt = Gtk.FileFilter()
        flt.set_name("Imagens")
        flt.add_mime_type("image/*")
        chooser.add_filter(flt)
        if self.cfg["background_image"]:
            chooser.set_filename(self.cfg["background_image"])
        chooser.connect("file-set", lambda c: self.cfg.set("background_image", c.get_filename() or ""))
        clear = Gtk.Button(label="Remover")
        clear.connect("clicked", lambda b: (chooser.unselect_all(), self.cfg.set("background_image", "")))
        bbox.pack_start(chooser, False, False, 0)
        bbox.pack_start(clear, False, False, 0)
        p.row_widget("Imagem de fundo", bbox, "Funciona melhor com imagens escuras ou suaves.")

        p.header("Janela")
        p.row_widget("Barra de título integrada", self.switch("use_headerbar"),
                     "Botões dentro da barra de título (estilo GNOME). Vale para janelas novas.")
        p.row_widget("Mostrar texto nos botões", self.switch("show_button_labels"))
        return p

    def _view(self):
        p = Page()
        p.header("Geral")
        p.row_widget("Visualização padrão", self.combo("default_view", [("list", "Lista"), ("grid", "Grade")]))
        p.row_widget("Abrir com um clique", self.switch("single_click"),
                     "Desligado: dois cliques abrem, como no Nautilus.")
        p.row_widget("Mostrar arquivos ocultos", self.switch("show_hidden"))
        p.row_widget("Pastas antes dos arquivos", self.switch("folders_first"))
        p.row_widget("Ordenar por", self.combo("sort_by", [("name", "Nome"), ("size", "Tamanho"),
                                                          ("modified", "Data de modificação"), ("type", "Tipo")]))
        p.row_widget("Ordem decrescente", self.switch("sort_desc"))

        p.header("Tamanhos")
        p.row_widget("Ícones na lista (px)", self.spin("list_icon_size", 16, 128))
        p.row_widget("Ícones na grade (px)", self.spin("grid_icon_size", 24, 256, 8))
        p.row_widget("Largura dos itens na grade (px)", self.spin("grid_item_width", 60, 320, 5))
        p.row_widget("Espaçamento das linhas da lista (px)", self.spin("row_padding", 0, 20))
        p.row_widget("Ícones da barra lateral (px)", self.spin("sidebar_icon_size", 12, 48))

        p.header("Miniaturas")
        p.row_widget("Mostrar miniaturas", self.switch("show_thumbnails"),
                     "Usa as miniaturas já geradas pelo sistema e cria as de imagens.")
        p.row_widget("Tamanho máximo para gerar miniatura (MB)", self.spin("thumbnail_max_mb", 1, 500))

        p.header("Formatos")
        date = self.entry("date_format", 18)
        preview = Gtk.Label()
        preview.get_style_context().add_class("dim-label")

        def update_preview(*a):
            import time
            try:
                preview.set_text("ex.: " + time.strftime(date.get_text()))
            except ValueError:
                preview.set_text("formato inválido")

        date.connect("changed", update_preview)
        update_preview()
        dbox = Gtk.Box(spacing=8)
        dbox.pack_start(preview, False, False, 0)
        dbox.pack_start(date, False, False, 0)
        p.row_widget("Formato da data", dbox, "%d dia, %m mês, %Y ano, %H:%M hora, %b mês abreviado.")
        p.row_widget("Unidades de tamanho", self.combo("size_units", [
            ("si", "kB, MB, GB (base 1000, padrão do Zorin)"), ("iec", "KiB, MiB, GiB (base 1024)")]))

        p.header("Colunas da lista")
        for key, label in (("size", "Tamanho"), ("type", "Tipo"), ("modified", "Modificado"),
                           ("permissions", "Permissões"), ("owner", "Dono")):
            p.row_widget(label, self.switch("list_columns", key))
        return p

    def _layout(self):
        p = Page()
        p.header("Barra lateral")
        p.row_widget("Mostrar barra lateral", self.switch("show_sidebar"))
        p.row_widget("Posição", self.combo("sidebar_position", [("left", "Esquerda"), ("right", "Direita")]))
        p.row_widget("Largura (px)", self.spin("sidebar_width", 120, 600, 10))
        for key, label in (("places", "Seção Locais"), ("bookmarks", "Seção Favoritos"),
                           ("devices", "Seção Dispositivos"), ("other", "Seção Outros")):
            p.row_widget(label, self.switch("sidebar_sections", key))

        p.header("Abas e painéis")
        p.row_widget("Posição das abas", self.combo("tab_position", [
            ("top", "Em cima"), ("bottom", "Embaixo"), ("left", "À esquerda"), ("right", "À direita")]))
        p.row_widget("Sempre mostrar a barra de abas", self.switch("always_show_tabs"))
        p.row_widget("Painel duplo", self.switch("dual_pane"),
                     "Duas pastas lado a lado; arraste arquivos de uma para a outra.")
        p.row_widget("Divisão do painel duplo", self.combo("dual_pane_orientation", [
            ("horizontal", "Lado a lado"), ("vertical", "Um em cima do outro")]))

        p.header("Outros")
        p.row_widget("Barra de caminho", self.combo("pathbar_style", [
            ("buttons", "Botões clicáveis"), ("entry", "Campo de texto")]))
        p.row_widget("Mostrar barra de status", self.switch("show_statusbar"))
        p.row_widget("Mostrar Compactar / Extrair no menu", self.switch("show_archive_actions"))
        sbox = Gtk.Box(spacing=6)
        start = self.entry("start_folder", 22)
        start.set_placeholder_text("Pasta pessoal")
        pick = Gtk.Button.new_from_icon_name("folder-open-symbolic", Gtk.IconSize.BUTTON)

        def choose(b):
            dlg = Gtk.FileChooserNative.new("Pasta inicial", self, Gtk.FileChooserAction.SELECT_FOLDER,
                                            "Escolher", "Cancelar")
            if dlg.run() == Gtk.ResponseType.ACCEPT:
                start.set_text(dlg.get_filename())
            dlg.destroy()

        pick.connect("clicked", choose)
        sbox.pack_start(start, False, False, 0)
        sbox.pack_start(pick, False, False, 0)
        p.row_widget("Pasta ao abrir", sbox)
        return p

    # ------------------------------------------------------------ barra de ferramentas
    def _toolbar(self):
        p = Page()
        p.header("Botões da barra de ferramentas")
        info = Gtk.Label(xalign=0, label="Marque os botões que quer ver, escolha o lado e use as setas para "
                                         "mudar a ordem. A barra de caminho fica sempre no meio.")
        info.set_line_wrap(True)
        info.get_style_context().add_class("dim-label")
        p.full(info)
        store = Gtk.ListStore(bool, str, str, bool)  # visível, id, rótulo, à esquerda
        for item in self.cfg["toolbar"]:
            icon, label, _ = TOOLBAR_BUTTONS[item["id"]]
            store.append([item.get("visible", False), item["id"], label, item.get("side") == "left"])
        tree = Gtk.TreeView(model=store)
        tree.set_reorderable(True)

        def save(*a):
            self.cfg.set("toolbar", [{"id": r[1], "side": "left" if r[3] else "right", "visible": r[0]}
                                     for r in store])

        def toggled(renderer, path, col):
            store[path][col] = not store[path][col]
            save()

        r1 = Gtk.CellRendererToggle()
        r1.connect("toggled", toggled, 0)
        tree.append_column(Gtk.TreeViewColumn("Mostrar", r1, active=0))
        icon_r = Gtk.CellRendererPixbuf()
        col = Gtk.TreeViewColumn("Botão")
        col.pack_start(icon_r, False)
        col.set_cell_data_func(icon_r, lambda c, cell, m, it, d: cell.set_property(
            "icon-name", TOOLBAR_BUTTONS[m[it][1]][0]))
        txt = Gtk.CellRendererText()
        col.pack_start(txt, True)
        col.add_attribute(txt, "text", 2)
        col.set_expand(True)
        tree.append_column(col)
        r2 = Gtk.CellRendererToggle()
        r2.connect("toggled", toggled, 3)
        tree.append_column(Gtk.TreeViewColumn("À esquerda do caminho", r2, active=3))
        store.connect("row-deleted", save)  # arrastar para reordenar
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(380)
        sw.add(tree)
        p.full(sw)

        bbox = Gtk.Box(spacing=6)

        def move(step):
            model, it = tree.get_selection().get_selected()
            if it is None:
                return
            other = model.iter_previous(it) if step < 0 else model.iter_next(it)
            if other is not None:
                model.swap(it, other)
                save()

        for icon, tip, step in (("go-up-symbolic", "Subir", -1), ("go-down-symbolic", "Descer", 1)):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda btn, s=step: move(s))
            bbox.pack_start(b, False, False, 0)
        reset = Gtk.Button(label="Restaurar padrão")

        def do_reset(b):
            store.clear()
            for item in DEFAULT_TOOLBAR:
                store.append([item["visible"], item["id"], TOOLBAR_BUTTONS[item["id"]][1], item["side"] == "left"])
            save()

        reset.connect("clicked", do_reset)
        bbox.pack_end(reset, False, False, 0)
        p.full(bbox)
        return p

    # ------------------------------------------------------------ atalhos
    def _shortcuts(self):
        p = Page()
        p.header("Atalhos de teclado")
        info = Gtk.Label(xalign=0, label="Clique duas vezes no atalho e pressione a nova combinação. "
                                         "Backspace remove o atalho; Esc cancela.")
        info.set_line_wrap(True)
        info.get_style_context().add_class("dim-label")
        p.full(info)
        store = Gtk.ListStore(str, str, int, Gdk.ModifierType)

        def fill():
            store.clear()
            for action, label in ACTION_LABELS.items():
                accel = self.cfg["keybindings"].get(action, "")
                key, mods = Gtk.accelerator_parse(accel) if accel else (0, 0)
                store.append([action, label, key, Gdk.ModifierType(mods)])

        fill()
        tree = Gtk.TreeView(model=store)
        tree.append_column(Gtk.TreeViewColumn("Ação", Gtk.CellRendererText(), text=1))
        tree.get_column(0).set_expand(True)
        accel_r = Gtk.CellRendererAccel()
        accel_r.set_property("editable", True)
        accel_r.set_property("accel-mode", Gtk.CellRendererAccelMode.GTK)
        tree.append_column(Gtk.TreeViewColumn("Atalho", accel_r, accel_key=2, accel_mods=3))
        status = Gtk.Label(xalign=0)

        def set_binding(path, key, mods):
            action = store[path][0]
            accel = Gtk.accelerator_name(key, mods) if key else ""
            binds = dict(self.cfg["keybindings"])
            msg = ""
            if accel:
                for other, value in list(binds.items()):
                    if other != action and value:
                        k2, m2 = Gtk.accelerator_parse(value)
                        if k2 == key and int(m2) == int(mods):
                            binds[other] = ""
                            msg = "O atalho foi removido de “%s”." % ACTION_LABELS.get(other, other)
            binds[action] = accel
            self.cfg.set("keybindings", binds)
            status.set_text(msg)
            fill()

        accel_r.connect("accel-edited", lambda r, path, key, mods, hw: set_binding(path, key, mods))
        accel_r.connect("accel-cleared", lambda r, path: set_binding(path, 0, 0))
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(420)
        sw.add(tree)
        p.full(sw)
        p.full(status)
        reset = Gtk.Button(label="Restaurar atalhos padrão")
        reset.set_halign(Gtk.Align.END)
        reset.connect("clicked", lambda b: (self.cfg.set("keybindings", dict(DEFAULT_KEYBINDINGS)), fill()))
        p.full(reset)
        return p

    # ------------------------------------------------------------ ações personalizadas
    def _actions(self):
        p = Page()
        p.header("Ações personalizadas no menu do botão direito")
        info = Gtk.Label(xalign=0)
        info.set_markup(
            "Rode qualquer comando sobre os arquivos selecionados. Variáveis:\n"
            "<tt>%f</tt> primeiro caminho · <tt>%F</tt> todos os caminhos · "
            "<tt>%n</tt> primeiro nome · <tt>%N</tt> todos os nomes · <tt>%d</tt> pasta atual\n"
            "Os valores já entram entre aspas, então nomes com espaço funcionam.")
        info.set_line_wrap(True)
        p.full(info)

        paned = Gtk.Box(spacing=12)
        p.full(paned)
        self.act_store = Gtk.ListStore(bool, str)
        tree = Gtk.TreeView(model=self.act_store)
        tree.set_headers_visible(False)
        tog = Gtk.CellRendererToggle()
        tree.append_column(Gtk.TreeViewColumn("", tog, active=0))
        tree.append_column(Gtk.TreeViewColumn("Nome", Gtk.CellRendererText(), text=1))
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(230, 300)
        sw.add(tree)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.pack_start(sw, True, True, 0)
        btns = Gtk.Box(spacing=6)
        add = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
        add.set_tooltip_text("Nova ação")
        rem = Gtk.Button.new_from_icon_name("list-remove-symbolic", Gtk.IconSize.BUTTON)
        rem.set_tooltip_text("Remover ação")
        btns.pack_start(add, False, False, 0)
        btns.pack_start(rem, False, False, 0)
        left.pack_start(btns, False, False, 0)
        paned.pack_start(left, False, False, 0)

        form = Gtk.Grid(column_spacing=10, row_spacing=10)
        form.set_hexpand(True)
        name = Gtk.Entry()
        command = Gtk.Entry()
        command.set_placeholder_text("ex.: gimp %F")
        applies = Gtk.ComboBoxText()
        for k, v in APPLIES_LABELS.items():
            applies.append(k, v)
        exts = Gtk.Entry()
        exts.set_placeholder_text("ex.: jpg, png (vazio = qualquer)")
        output = Gtk.ComboBoxText()
        for k, v in OUTPUT_LABELS.items():
            output.append(k, v)
        for i, (label, widget) in enumerate((("Nome", name), ("Comando", command), ("Aparece em", applies),
                                             ("Extensões", exts), ("Execução", output))):
            form.attach(Gtk.Label(label=label, xalign=1), 0, i, 1, 1)
            widget.set_hexpand(True)
            form.attach(widget, 1, i, 1, 1)
        test = Gtk.Label(xalign=0)
        test.get_style_context().add_class("dim-label")
        test.set_line_wrap(True)
        form.attach(test, 1, 5, 1, 1)
        paned.pack_start(form, True, True, 0)

        state = {"index": None, "loading": False}

        def actions():
            return copy.deepcopy(self.cfg["custom_actions"])

        def refill(select=None):
            self.act_store.clear()
            for a in self.cfg["custom_actions"]:
                self.act_store.append([a.get("enabled", True), a.get("name", "")])
            if select is not None and 0 <= select < len(self.act_store):
                tree.get_selection().select_path(Gtk.TreePath(select))

        def load(idx):
            state["index"] = idx
            state["loading"] = True
            a = self.cfg["custom_actions"][idx] if idx is not None else {}
            name.set_text(a.get("name", ""))
            command.set_text(a.get("command", ""))
            applies.set_active_id(a.get("applies", "items"))
            exts.set_text(a.get("extensions", ""))
            output.set_active_id(a.get("output", "none"))
            form.set_sensitive(idx is not None)
            state["loading"] = False
            check_cmd()

        def check_cmd():
            cmd = command.get_text().strip().split(" ")[0] if command.get_text().strip() else ""
            if cmd and not cmd.startswith(("%", "/", ".")) and GLib.find_program_in_path(cmd) is None:
                test.set_text("Aviso: o programa “%s” não foi encontrado neste computador." % cmd)
            else:
                test.set_text("")

        def store_field(*a):
            if state["loading"] or state["index"] is None:
                return
            acts = actions()
            act = acts[state["index"]]
            act["name"] = name.get_text()
            act["command"] = command.get_text()
            act["applies"] = applies.get_active_id() or "items"
            act["extensions"] = exts.get_text()
            act["output"] = output.get_active_id() or "none"
            self.cfg.set("custom_actions", acts)
            self.act_store[state["index"]][1] = act["name"]
            check_cmd()

        for w in (name, command, exts):
            w.connect("changed", store_field)
        for w in (applies, output):
            w.connect("changed", store_field)

        def on_select(sel):
            model, it = sel.get_selected()
            load(model.get_path(it).get_indices()[0] if it else None)

        tree.get_selection().connect("changed", on_select)

        def on_toggle(r, path):
            acts = actions()
            i = int(path)
            acts[i]["enabled"] = not acts[i].get("enabled", True)
            self.cfg.set("custom_actions", acts)
            self.act_store[path][0] = acts[i]["enabled"]

        tog.connect("toggled", on_toggle)

        def on_add(b):
            acts = actions()
            acts.append({"name": "Nova ação", "command": "", "applies": "items",
                         "extensions": "", "output": "none", "enabled": True})
            self.cfg.set("custom_actions", acts)
            refill(len(acts) - 1)
            name.grab_focus()

        def on_remove(b):
            if state["index"] is None:
                return
            acts = actions()
            del acts[state["index"]]
            self.cfg.set("custom_actions", acts)
            refill()
            load(None)

        add.connect("clicked", on_add)
        rem.connect("clicked", on_remove)
        refill(0 if self.cfg["custom_actions"] else None)
        if not self.cfg["custom_actions"]:
            load(None)
        return p

    # ------------------------------------------------------------ CSS
    def _css(self):
        p = Page()
        p.header("CSS personalizado")
        info = Gtk.Label(xalign=0)
        info.set_markup("Aplicado por cima do tema — controle total da aparência. Arquivo: <tt>%s</tt>"
                        % GLib.markup_escape_text(CSS_FILE))
        info.set_line_wrap(True)
        p.full(info)
        p.row_widget("Ativar CSS personalizado", self.switch("custom_css_enabled"))
        view = Gtk.TextView()
        view.set_monospace(True)
        view.set_left_margin(8)
        view.set_top_margin(8)
        buf = view.get_buffer()
        try:
            with open(CSS_FILE, encoding="utf-8") as fh:
                buf.set_text(fh.read())
        except OSError:
            buf.set_text(DEFAULT_CSS)
        sw = Gtk.ScrolledWindow()
        sw.set_min_content_height(360)
        sw.set_shadow_type(Gtk.ShadowType.IN)
        sw.add(view)
        p.full(sw)
        status = Gtk.Label(xalign=0)
        status.set_line_wrap(True)
        bbox = Gtk.Box(spacing=6)

        def apply(b):
            text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
            try:
                os.makedirs(CONFIG_DIR, exist_ok=True)
                with open(CSS_FILE, "w", encoding="utf-8") as fh:
                    fh.write(text)
            except OSError as exc:
                status.set_text("Erro ao salvar: %s" % exc)
                return
            err = self.app.style.load_user_css()
            status.set_text("Erro no CSS: %s" % err if err else "CSS aplicado.")

        def reload(b):
            try:
                with open(CSS_FILE, encoding="utf-8") as fh:
                    buf.set_text(fh.read())
                status.set_text("Recarregado do arquivo.")
            except OSError as exc:
                status.set_text(str(exc))

        for label, cb in (("Salvar e aplicar", apply), ("Recarregar do arquivo", reload)):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            bbox.pack_start(b, False, False, 0)
        example = Gtk.Button(label="Restaurar exemplo")
        example.connect("clicked", lambda b: buf.set_text(DEFAULT_CSS))
        bbox.pack_end(example, False, False, 0)
        p.full(bbox)
        p.full(status)
        return p

    # ------------------------------------------------------------ avançado
    def _advanced(self):
        p = Page()
        p.header("Comportamento")
        p.row_widget("Confirmar antes de mover para a lixeira", self.switch("confirm_trash"))
        p.row_widget("Confirmar antes de excluir permanentemente", self.switch("confirm_delete"))
        p.row_widget("Comando do terminal", self.entry("terminal_command", 26),
                     "Ex.: gnome-terminal, tilix, kitty, alacritty. Abre na pasta atual.")

        p.header("Arquivo de configuração")
        info = Gtk.Label(xalign=0)
        info.set_markup("Tudo fica em <tt>%s</tt>. Exporte para levar sua personalização para outro "
                        "computador." % GLib.markup_escape_text(CONFIG_DIR))
        info.set_line_wrap(True)
        p.full(info)
        bbox = Gtk.Box(spacing=6)

        def open_dir(b):
            os.makedirs(CONFIG_DIR, exist_ok=True)
            self.app.new_window([CONFIG_DIR])

        def export(b):
            dlg = Gtk.FileChooserNative.new("Exportar configuração", self, Gtk.FileChooserAction.SAVE,
                                            "Exportar", "Cancelar")
            dlg.set_current_name("explora-config.json")
            dlg.set_do_overwrite_confirmation(True)
            if dlg.run() == Gtk.ResponseType.ACCEPT:
                try:
                    self.cfg.export_to(dlg.get_filename())
                except OSError as exc:
                    dialogs.error(self, "Não foi possível exportar", str(exc))
            dlg.destroy()

        def import_(b):
            dlg = Gtk.FileChooserNative.new("Importar configuração", self, Gtk.FileChooserAction.OPEN,
                                            "Importar", "Cancelar")
            if dlg.run() == Gtk.ResponseType.ACCEPT:
                try:
                    self.cfg.import_from(dlg.get_filename())
                    self._reopen()
                except (OSError, ValueError) as exc:
                    dialogs.error(self, "Arquivo inválido", str(exc))
            dlg.destroy()

        def reset(b):
            if dialogs.confirm(self, "Restaurar todas as preferências?",
                               "Tema, atalhos, barra de ferramentas e ações voltam ao padrão. "
                               "O CSS personalizado é mantido.", "Restaurar", destructive=True):
                self.cfg.reset()
                self._reopen()

        for label, cb in (("Abrir pasta", open_dir), ("Exportar…", export), ("Importar…", import_)):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            bbox.pack_start(b, False, False, 0)
        r = Gtk.Button(label="Restaurar padrões")
        r.get_style_context().add_class("destructive-action")
        r.connect("clicked", reset)
        bbox.pack_end(r, False, False, 0)
        p.full(bbox)
        return p

    def _reopen(self):
        parent = self.get_transient_for()
        page = self.stack.get_visible_child_name()
        self.destroy()
        win = PreferencesWindow(self.app, parent)
        self.app.prefs_window = win
        win.connect("destroy", lambda w: setattr(self.app, "prefs_window", None))
        win.stack.set_visible_child_name(page)
        win.present()
