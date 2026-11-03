"""Diálogos: nome, confirmação, conflito, propriedades, saída de comando."""

import os
import stat
import threading

from gi.repository import Gio, GLib, Gtk, Pango

from . import fileops, utils


def _dialog(parent, title):
    dlg = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    dlg.set_default_size(420, -1)
    dlg.get_content_area().set_spacing(8)
    dlg.get_content_area().set_border_width(12)
    return dlg


def ask_name(parent, title, label, initial="", ok_label="OK", select_base=True, validate_dir=None):
    dlg = _dialog(parent, title)
    dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    ok = dlg.add_button(ok_label, Gtk.ResponseType.OK)
    ok.get_style_context().add_class("suggested-action")
    dlg.set_default_response(Gtk.ResponseType.OK)
    box = dlg.get_content_area()
    box.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
    entry = Gtk.Entry(text=initial)
    entry.set_activates_default(True)
    box.pack_start(entry, False, False, 0)
    warn = Gtk.Label(xalign=0)
    warn.get_style_context().add_class("dim-label")
    box.pack_start(warn, False, False, 0)

    def check(*a):
        name = entry.get_text().strip()
        msg = ""
        if not name:
            msg = "O nome não pode ficar vazio."
        elif "/" in name:
            msg = "O nome não pode conter “/”."
        elif name in (".", ".."):
            msg = "Nome reservado."
        elif validate_dir and name != initial and os.path.lexists(os.path.join(validate_dir, name)):
            msg = "Já existe um item com esse nome."
        elif name.startswith("."):
            msg = "Itens que começam com “.” ficam ocultos."
            warn.set_text(msg)
            ok.set_sensitive(True)
            return
        warn.set_text(msg)
        ok.set_sensitive(not msg)

    entry.connect("changed", check)
    check()
    dlg.show_all()
    if select_base and initial:
        base, ext = utils.split_ext(initial)
        entry.grab_focus()
        entry.select_region(0, len(base) if ext else -1)
    resp = dlg.run()
    text = entry.get_text().strip()
    dlg.destroy()
    if resp == Gtk.ResponseType.OK and text:
        return text
    return None


def confirm(parent, title, text, ok_label="OK", destructive=False):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.QUESTION,
                            buttons=Gtk.ButtonsType.NONE, text=title)
    dlg.format_secondary_text(text)
    dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    btn = dlg.add_button(ok_label, Gtk.ResponseType.OK)
    btn.get_style_context().add_class("destructive-action" if destructive else "suggested-action")
    dlg.set_default_response(Gtk.ResponseType.CANCEL if destructive else Gtk.ResponseType.OK)
    resp = dlg.run()
    dlg.destroy()
    return resp == Gtk.ResponseType.OK


def error(parent, title, text=""):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR,
                            buttons=Gtk.ButtonsType.CLOSE, text=title)
    if text:
        if len(text) > 1500:
            text = text[:1500] + "\n…"
        dlg.format_secondary_text(text)
    dlg.run()
    dlg.destroy()


def ask_conflict(parent, name, src_is_dir, dst_is_dir, remaining):
    """Retorna (escolha, aplicar_a_todos). escolha: replace|keep|skip|cancel."""
    if src_is_dir and dst_is_dir:
        title = "Já existe uma pasta chamada “%s”" % name
        detail = "Mesclar junta o conteúdo das duas pastas; arquivos com o mesmo nome serão substituídos."
        replace_label = "Mesclar"
    else:
        title = "Já existe um item chamado “%s”" % name
        detail = "Substituir apaga o item existente no destino."
        replace_label = "Substituir"
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.WARNING,
                            buttons=Gtk.ButtonsType.NONE, text=title)
    dlg.format_secondary_text(detail)
    check = Gtk.CheckButton(label="Aplicar aos %d conflitos restantes" % remaining)
    if remaining > 0:
        dlg.get_message_area().pack_start(check, False, False, 0)
        check.show()
    dlg.add_button("Cancelar", 0)
    dlg.add_button("Pular", 1)
    dlg.add_button("Manter ambos", 2)
    b = dlg.add_button(replace_label, 3)
    b.get_style_context().add_class("destructive-action")
    resp = dlg.run()
    apply_all = check.get_active()
    dlg.destroy()
    return {0: "cancel", 1: "skip", 2: "keep", 3: "replace"}.get(resp, "cancel"), apply_all


def show_output(parent, title, text):
    dlg = _dialog(parent, title)
    dlg.set_default_size(640, 360)
    dlg.add_button("Copiar", 1)
    dlg.add_button("Fechar", Gtk.ResponseType.CLOSE)
    view = Gtk.TextView()
    view.set_editable(False)
    view.set_monospace(True)
    view.get_buffer().set_text(text)
    sw = Gtk.ScrolledWindow()
    sw.set_vexpand(True)
    sw.add(view)
    dlg.get_content_area().pack_start(sw, True, True, 0)
    dlg.show_all()
    while True:
        resp = dlg.run()
        if resp == 1:
            Gtk.Clipboard.get_default(dlg.get_display()).set_text(text, -1)
            continue
        break
    dlg.destroy()


def open_with(parent, path):
    gfile = Gio.File.new_for_path(path)
    dlg = Gtk.AppChooserDialog.new(parent, Gtk.DialogFlags.MODAL, gfile)
    widget = dlg.get_widget()
    widget.set_show_all(True)
    widget.set_show_fallback(True)
    widget.set_show_other(True)
    check = Gtk.CheckButton(label="Usar sempre para este tipo de arquivo")
    dlg.get_content_area().pack_start(check, False, False, 6)
    check.show()
    resp = dlg.run()
    app = dlg.get_app_info() if resp == Gtk.ResponseType.OK else None
    always = check.get_active()
    dlg.destroy()
    if app is None:
        return
    try:
        if always:
            info = gfile.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
            app.set_as_default_for_type(info.get_content_type())
        ctx = parent.get_display().get_app_launch_context()
        app.launch([gfile], ctx)
    except GLib.Error as exc:
        error(parent, "Não foi possível abrir o arquivo", exc.message)


class PropertiesDialog(Gtk.Dialog):
    def __init__(self, parent, paths, cfg):
        title = "Propriedades" if len(paths) != 1 else "Propriedades de %s" % utils.display_name_for_path(paths[0])
        super().__init__(title=title, transient_for=parent, modal=False)
        self.cfg = cfg
        self.paths = paths
        self.set_default_size(440, -1)
        self.add_button("Fechar", Gtk.ResponseType.CLOSE)
        self.connect("response", lambda d, r: d.destroy())
        self.cancelled = False
        self.connect("destroy", lambda *a: setattr(self, "cancelled", True))

        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        grid.set_border_width(16)
        self.get_content_area().pack_start(grid, True, True, 0)
        self.row = 0

        if len(paths) == 1:
            path = paths[0]
            gfile = Gio.File.new_for_path(path)
            try:
                info = gfile.query_info("standard::*,time::*,unix::*,access::*",
                                        Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
            except GLib.Error as exc:
                self._add(grid, "Erro", exc.message)
                self.show_all()
                return
            icon = Gtk.Image.new_from_gicon(info.get_icon(), Gtk.IconSize.DIALOG)
            icon.set_pixel_size(64)
            grid.attach(icon, 0, self.row, 2, 1)
            self.row += 1
            self._add(grid, "Nome", info.get_display_name())
            ctype = info.get_content_type() or ""
            self._add(grid, "Tipo", "%s (%s)" % (Gio.content_type_get_description(ctype), ctype))
            if info.get_is_symlink():
                self._add(grid, "Aponta para", info.get_symlink_target() or "")
            self._add(grid, "Local", os.path.dirname(path))
            is_dir = os.path.isdir(path) and not os.path.islink(path)
            self.size_label = self._add(grid, "Tamanho", "calculando…" if is_dir else
                                        "%s (%s bytes)" % (utils.human_size(info.get_size(), cfg["size_units"]),
                                                           format(info.get_size(), ",").replace(",", ".")))
            fmt = cfg["date_format"]
            for attr, label in (("time::modified", "Modificado"), ("time::access", "Acessado"),
                                ("time::created", "Criado")):
                if info.has_attribute(attr):
                    self._add(grid, label, utils.format_date(info.get_attribute_uint64(attr), fmt))
            mode = info.get_attribute_uint32("unix::mode")
            uid = info.get_attribute_uint32("unix::uid")
            gid = info.get_attribute_uint32("unix::gid")
            self._add(grid, "Dono", utils.owner_name(uid, gid))
            self._add(grid, "Permissões", "%s (%o)" % (utils.permissions_text(mode), stat.S_IMODE(mode)))
            try:
                fs = gfile.query_filesystem_info("filesystem::free,filesystem::size", None)
                free = fs.get_attribute_uint64("filesystem::free")
                total = fs.get_attribute_uint64("filesystem::size")
                self._add(grid, "Espaço livre", "%s de %s" % (utils.human_size(free, cfg["size_units"]),
                                                              utils.human_size(total, cfg["size_units"])))
            except GLib.Error:
                pass
            if not is_dir and os.access(path, os.W_OK) and not info.get_is_symlink():
                exe = Gtk.CheckButton(label="Permitir executar como programa")
                exe.set_active(bool(mode & stat.S_IXUSR))
                exe.connect("toggled", self._toggle_exec, path)
                grid.attach(exe, 0, self.row, 2, 1)
                self.row += 1
            if is_dir:
                self._count_async([path])
        else:
            self._add(grid, "Itens", "%d selecionados" % len(paths))
            self._add(grid, "Local", os.path.dirname(paths[0]))
            self.size_label = self._add(grid, "Tamanho total", "calculando…")
            self._count_async(paths)
        self.show_all()

    def _add(self, grid, key, value):
        k = Gtk.Label(label=key, xalign=1)
        k.get_style_context().add_class("dim-label")
        v = Gtk.Label(label=value, xalign=0)
        v.set_selectable(True)
        v.set_line_wrap(True)
        v.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        v.set_max_width_chars(48)
        grid.attach(k, 0, self.row, 1, 1)
        grid.attach(v, 1, self.row, 1, 1)
        self.row += 1
        return v

    def _toggle_exec(self, check, path):
        try:
            mode = os.stat(path).st_mode
            if check.get_active():
                mode |= stat.S_IXUSR | (stat.S_IXGRP if mode & stat.S_IRGRP else 0) | \
                        (stat.S_IXOTH if mode & stat.S_IROTH else 0)
            else:
                mode &= ~(stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.chmod(path, mode)
        except OSError as exc:
            error(self, "Não foi possível alterar a permissão", str(exc))

    def _count_async(self, paths):
        units = self.cfg["size_units"]

        def work():
            files = dirs = size = 0
            for p in paths:
                if self.cancelled:
                    return
                if os.path.isdir(p) and not os.path.islink(p):
                    f, d, s = fileops.count_dir(p)
                    files += f
                    dirs += d + (1 if len(paths) > 1 else 0)
                    size += s
                else:
                    files += 1
                    try:
                        size += os.lstat(p).st_size
                    except OSError:
                        pass
            text = "%s — %d arquivos, %d pastas" % (utils.human_size(size, units), files, dirs)
            GLib.idle_add(self._set_size, text)

        threading.Thread(target=work, daemon=True).start()

    def _set_size(self, text):
        if not self.cancelled:
            self.size_label.set_text(text)
        return False
