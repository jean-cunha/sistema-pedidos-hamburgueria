"""Funções auxiliares: formatação, ícones, nomes únicos, lixeira."""

import grp
import hashlib
import os
import pwd
import stat
import time
import urllib.parse

from gi.repository import GdkPixbuf, Gio, GLib, Gtk

HOME = os.path.expanduser("~")
TRASH_DIR = os.path.join(GLib.get_user_data_dir(), "Trash")
TRASH_FILES = os.path.join(TRASH_DIR, "files")
TRASH_INFO = os.path.join(TRASH_DIR, "info")


def human_size(size, units="si"):
    if size is None or size < 0:
        return ""
    base = 1000.0 if units == "si" else 1024.0
    names = ["kB", "MB", "GB", "TB", "PB"] if units == "si" else ["KiB", "MiB", "GiB", "TiB", "PiB"]
    if size < base:
        return "%d bytes" % size if size != 1 else "1 byte"
    value = float(size)
    for name in names:
        value /= base
        if value < base or name == names[-1]:
            text = ("%.1f" % value).replace(".", ",")
            if text.endswith(",0"):
                text = text[:-2]
            return "%s %s" % (text, name)
    return str(size)


def format_date(ts, fmt):
    if not ts:
        return ""
    try:
        return time.strftime(fmt, time.localtime(ts))
    except (ValueError, OverflowError, OSError):
        return ""


def permissions_text(mode):
    return stat.filemode(mode) if mode else ""


_owner_cache = {}


def owner_name(uid, gid=None):
    key = (uid, gid)
    if key not in _owner_cache:
        try:
            user = pwd.getpwuid(uid).pw_name
        except (KeyError, TypeError):
            user = str(uid)
        if gid is not None:
            try:
                group = grp.getgrgid(gid).gr_name
            except (KeyError, TypeError):
                group = str(gid)
            _owner_cache[key] = "%s:%s" % (user, group)
        else:
            _owner_cache[key] = user
    return _owner_cache[key]


_icon_cache = {}


def icon_for_gicon(gicon, size):
    """Converte um Gio.Icon em pixbuf do tamanho pedido, com cache."""
    if gicon is None:
        key = ("text-x-generic", size)
    else:
        key = (gicon.to_string(), size)
    if key in _icon_cache:
        return _icon_cache[key]
    theme = Gtk.IconTheme.get_default()
    pixbuf = None
    if gicon is not None:
        info = theme.lookup_by_gicon(gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
        if info is not None:
            try:
                pixbuf = info.load_icon()
            except GLib.Error:
                pixbuf = None
    if pixbuf is None:
        for name in ("text-x-generic", "unknown", "image-missing"):
            try:
                pixbuf = theme.load_icon(name, size, Gtk.IconLookupFlags.FORCE_SIZE)
                break
            except GLib.Error:
                continue
    _icon_cache[key] = pixbuf
    return pixbuf


def icon_by_name(name, size):
    return icon_for_gicon(Gio.ThemedIcon.new_with_default_fallbacks(name), size)


def clear_icon_cache():
    _icon_cache.clear()


def thumbnail_cache_path(path):
    """Miniatura já gerada pelo sistema (padrão freedesktop), se houver."""
    uri = Gio.File.new_for_path(path).get_uri()
    digest = hashlib.md5(uri.encode("utf-8")).hexdigest() + ".png"
    base = os.path.join(GLib.get_user_cache_dir(), "thumbnails")
    for sub in ("x-large", "large", "normal"):
        candidate = os.path.join(base, sub, digest)
        if os.path.exists(candidate):
            return candidate
    return None


def load_thumbnail(path, content_type, size, max_bytes):
    """Executa em thread: devolve um pixbuf ou None."""
    try:
        cached = thumbnail_cache_path(path)
        if cached:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(cached, size, size, True)
        if content_type and content_type.startswith("image/"):
            if os.path.getsize(path) <= max_bytes:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
                return pix.apply_embedded_orientation() if pix else None
    except (GLib.Error, OSError):
        return None
    return None


def unique_name(directory, name, suffix=" (cópia)"):
    """Gera um nome que não existe em `directory`, preservando a extensão."""
    candidate = os.path.join(directory, name)
    if not os.path.lexists(candidate):
        return name
    base, ext = split_ext(name)
    n = 1
    while True:
        tag = suffix if n == 1 else "%s %d)" % (suffix.rstrip(")"), n)
        new = base + tag + ext
        if not os.path.lexists(os.path.join(directory, new)):
            return new
        n += 1


def split_ext(name):
    """Separa extensão, tratando .tar.gz e afins como uma só."""
    lower = name.lower()
    for double in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst"):
        if lower.endswith(double) and len(name) > len(double):
            return name[: -len(double)], name[-len(double):]
    if name.startswith(".") and name.count(".") == 1:
        return name, ""
    base, ext = os.path.splitext(name)
    return base, ext


def is_inside(child, parent):
    child = os.path.realpath(child)
    parent = os.path.realpath(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def display_name_for_path(path):
    if path == HOME:
        return "Pasta pessoal"
    if path == "/":
        return "Computador"
    if os.path.realpath(path) == os.path.realpath(TRASH_FILES):
        return "Lixeira"
    return os.path.basename(path.rstrip(os.sep)) or path


def path_from_uri_or_path(text):
    text = text.strip()
    if not text:
        return None
    if text.startswith("file://"):
        return Gio.File.new_for_uri(text).get_path()
    if text.startswith("~"):
        return os.path.expanduser(text)
    return text


def special_dirs():
    """Pastas padrão do usuário (Documentos, Downloads...), na língua do sistema."""
    items = []
    mapping = [
        (GLib.UserDirectory.DIRECTORY_DESKTOP, "user-desktop-symbolic", "Área de trabalho"),
        (GLib.UserDirectory.DIRECTORY_DOCUMENTS, "folder-documents-symbolic", "Documentos"),
        (GLib.UserDirectory.DIRECTORY_DOWNLOAD, "folder-download-symbolic", "Downloads"),
        (GLib.UserDirectory.DIRECTORY_MUSIC, "folder-music-symbolic", "Músicas"),
        (GLib.UserDirectory.DIRECTORY_PICTURES, "folder-pictures-symbolic", "Imagens"),
        (GLib.UserDirectory.DIRECTORY_VIDEOS, "folder-videos-symbolic", "Vídeos"),
    ]
    for kind, icon, fallback in mapping:
        path = GLib.get_user_special_dir(kind)
        if path and os.path.isdir(path) and os.path.realpath(path) != os.path.realpath(HOME):
            items.append((path, icon, os.path.basename(path) or fallback))
    return items


def templates_dir():
    path = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_TEMPLATES)
    if path and os.path.isdir(path) and os.path.realpath(path) != os.path.realpath(HOME):
        return path
    return None


# -- Lixeira -------------------------------------------------------------------

def is_trash(path):
    try:
        return os.path.realpath(path) == os.path.realpath(TRASH_FILES)
    except OSError:
        return False


def ensure_trash():
    for d in (TRASH_FILES, TRASH_INFO):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass


def trash_original_path(trashed_path):
    """Lê o .trashinfo e devolve o caminho original do item."""
    name = os.path.basename(trashed_path)
    info = os.path.join(TRASH_INFO, name + ".trashinfo")
    try:
        with open(info, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("Path="):
                    raw = line[5:].strip()
                    return urllib.parse.unquote(raw)
    except OSError:
        return None
    return None


def trash_info_file(trashed_path):
    return os.path.join(TRASH_INFO, os.path.basename(trashed_path) + ".trashinfo")


def trash_count():
    try:
        return len(os.listdir(TRASH_FILES))
    except OSError:
        return 0


def bookmarks_file():
    return os.path.join(GLib.get_user_config_dir(), "gtk-3.0", "bookmarks")


def read_bookmarks():
    """Favoritos compartilhados com o Nautilus (~/.config/gtk-3.0/bookmarks)."""
    result = []
    try:
        with open(bookmarks_file(), encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                uri, _, label = line.partition(" ")
                if not uri.startswith("file://"):
                    continue
                path = Gio.File.new_for_uri(uri).get_path()
                if path:
                    result.append((path, label or os.path.basename(path.rstrip("/")) or path))
    except OSError:
        pass
    return result


def write_bookmarks(items):
    path = bookmarks_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for p, label in items:
            uri = Gio.File.new_for_path(p).get_uri()
            default = os.path.basename(p.rstrip("/"))
            fh.write(uri + (" " + label if label and label != default else "") + "\n")


def add_bookmark(path):
    items = read_bookmarks()
    if any(p == path for p, _ in items):
        return False
    items.append((path, os.path.basename(path.rstrip("/")) or path))
    write_bookmarks(items)
    return True


def remove_bookmark(path):
    items = [(p, l) for p, l in read_bookmarks() if p != path]
    write_bookmarks(items)


ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


def is_archive(path):
    lower = path.lower()
    return any(lower.endswith(s) for s in ARCHIVE_SUFFIXES)
