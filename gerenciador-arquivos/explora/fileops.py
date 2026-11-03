"""Operações de arquivo em segundo plano, com progresso e cancelamento.

A decisão de conflitos (substituir / manter ambos / pular) acontece na
thread principal antes de a tarefa começar; a thread só executa o plano.
"""

import errno
import os
import shutil
import tarfile
import threading
import zipfile

from gi.repository import Gio, GLib

from . import utils

CHUNK = 1024 * 1024


class Cancelled(Exception):
    pass


class Task:
    """Tarefa em thread. `work(task)` usa task.progress() e task.check()."""

    def __init__(self, label, work, on_done=None):
        self.label = label
        self.work = work
        self.on_done = on_done
        self.cancelled = False
        self.errors = []
        self.total = 0
        self.done = 0
        self.current = ""
        self._listeners = []

    def connect(self, cb):
        self._listeners.append(cb)

    def _emit(self):
        for cb in self._listeners:
            cb(self)
        return False

    def start(self):
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()

    def _run(self):
        try:
            self.work(self)
        except Cancelled:
            pass
        except Exception as exc:  # erro inesperado vira mensagem, não crash
            self.errors.append(str(exc))
        GLib.idle_add(self._finish)

    def _finish(self):
        self._emit()
        if self.on_done:
            self.on_done(self)
        return False

    def cancel(self):
        self.cancelled = True

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def progress(self, added=0, current=None):
        self.done += added
        if current is not None:
            self.current = current
        GLib.idle_add(self._emit)

    @property
    def fraction(self):
        if self.total <= 0:
            return 0.0
        return min(1.0, self.done / float(self.total))


# -- tamanho ------------------------------------------------------------------

def tree_size(path, task=None):
    if os.path.islink(path) or not os.path.isdir(path):
        try:
            return os.lstat(path).st_size
        except OSError:
            return 0
    total = 0
    for root, dirs, files in os.walk(path):
        if task:
            task.check()
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def count_dir(path):
    """(arquivos, pastas, bytes) para o diálogo de propriedades."""
    files = dirs = size = 0
    for root, dnames, fnames in os.walk(path):
        dirs += len(dnames)
        for f in fnames:
            files += 1
            try:
                size += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return files, dirs, size


# -- cópia --------------------------------------------------------------------

def _copy_file(src, dst, task):
    if os.path.islink(src):
        if os.path.lexists(dst):
            os.remove(dst)
        os.symlink(os.readlink(src), dst)
        return
    task.progress(current=os.path.basename(src))
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while True:
            task.check()
            buf = fin.read(CHUNK)
            if not buf:
                break
            fout.write(buf)
            task.progress(len(buf))
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass


def _copy_any(src, dst, task):
    if os.path.isdir(src) and not os.path.islink(src):
        os.makedirs(dst, exist_ok=True)
        for entry in os.scandir(src):
            task.check()
            try:
                _copy_any(entry.path, os.path.join(dst, entry.name), task)
            except Cancelled:
                raise
            except OSError as exc:
                task.errors.append("%s: %s" % (entry.path, exc.strerror or exc))
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass
    else:
        if os.path.isdir(dst) and not os.path.islink(dst):
            shutil.rmtree(dst)
        _copy_file(src, dst, task)


def _remove_any(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def transfer_task(plan, mode, on_done=None):
    """plan: lista de (origem, destino, substituir). mode: 'copy' ou 'move'."""
    label = "Copiando" if mode == "copy" else "Movendo"

    def work(task):
        # Movimentos no mesmo disco são instantâneos: não precisam de contagem.
        pending_copy = []
        for src, dst, replace in plan:
            task.check()
            if mode == "move":
                try:
                    if replace and os.path.lexists(dst):
                        if os.path.isdir(dst) and os.path.isdir(src) and not os.path.islink(src):
                            raise OSError(errno.EXDEV, "mesclar")
                        _remove_any(dst)
                    os.rename(src, dst)
                    continue
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        task.errors.append("%s: %s" % (src, exc.strerror or exc))
                        continue
            pending_copy.append((src, dst, replace))
        if not pending_copy:
            return
        task.total = sum(tree_size(src, task) for src, _, _ in pending_copy)
        task.progress()
        for src, dst, replace in pending_copy:
            task.check()
            try:
                if replace and os.path.lexists(dst):
                    both_dirs = os.path.isdir(dst) and os.path.isdir(src) and not os.path.islink(src)
                    if not both_dirs:  # pastas são mescladas; arquivos, substituídos
                        _remove_any(dst)
                _copy_any(src, dst, task)
                if mode == "move":
                    _remove_any(src)
            except Cancelled:
                raise
            except OSError as exc:
                task.errors.append("%s: %s" % (src, exc.strerror or exc))

    return Task(label, work, on_done)


def trash_task(paths, on_done=None):
    def work(task):
        task.total = len(paths)
        for p in paths:
            task.check()
            try:
                Gio.File.new_for_path(p).trash(None)
            except GLib.Error as exc:
                task.errors.append("%s: %s" % (os.path.basename(p), exc.message))
            task.progress(1, os.path.basename(p))

    return Task("Movendo para a lixeira", work, on_done)


def delete_task(paths, on_done=None):
    def work(task):
        task.total = len(paths)
        for p in paths:
            task.check()
            try:
                _remove_any(p)
                if utils.is_trash(os.path.dirname(p)):
                    info = utils.trash_info_file(p)
                    if os.path.exists(info):
                        os.remove(info)
            except OSError as exc:
                task.errors.append("%s: %s" % (os.path.basename(p), exc.strerror or exc))
            task.progress(1, os.path.basename(p))

    return Task("Excluindo", work, on_done)


def empty_trash_task(on_done=None):
    def work(task):
        names = os.listdir(utils.TRASH_FILES) if os.path.isdir(utils.TRASH_FILES) else []
        task.total = len(names)
        for n in names:
            task.check()
            p = os.path.join(utils.TRASH_FILES, n)
            try:
                _remove_any(p)
            except OSError as exc:
                task.errors.append("%s: %s" % (n, exc.strerror or exc))
            info = utils.trash_info_file(p)
            try:
                os.remove(info)
            except OSError:
                pass
            task.progress(1, n)
        # Metadados de tamanho da lixeira, se existirem, ficam desatualizados.
        try:
            os.remove(os.path.join(utils.TRASH_DIR, "directorysizes"))
        except OSError:
            pass

    return Task("Esvaziando a lixeira", work, on_done)


def restore_task(paths, on_done=None):
    def work(task):
        task.total = len(paths)
        for p in paths:
            task.check()
            original = utils.trash_original_path(p)
            if not original:
                task.errors.append("%s: local original desconhecido" % os.path.basename(p))
                continue
            target_dir = os.path.dirname(original)
            try:
                os.makedirs(target_dir, exist_ok=True)
                target = os.path.join(target_dir, utils.unique_name(target_dir, os.path.basename(original), " (restaurado)"))
                shutil.move(p, target)
                info = utils.trash_info_file(p)
                if os.path.exists(info):
                    os.remove(info)
            except OSError as exc:
                task.errors.append("%s: %s" % (os.path.basename(p), exc.strerror or exc))
            task.progress(1, os.path.basename(p))

    return Task("Restaurando", work, on_done)


# -- compactação ---------------------------------------------------------------

def compress_task(paths, archive_path, on_done=None):
    def work(task):
        task.total = sum(tree_size(p, task) for p in paths)
        base_dir = os.path.dirname(paths[0])
        fmt = "zip"
        lower = archive_path.lower()
        if lower.endswith((".tar.gz", ".tgz")):
            fmt = "w:gz"
        elif lower.endswith(".tar.xz"):
            fmt = "w:xz"
        elif lower.endswith(".tar"):
            fmt = "w"
        try:
            if fmt == "zip":
                with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for p in paths:
                        for full in _walk_all(p):
                            task.check()
                            arc = os.path.relpath(full, base_dir)
                            zf.write(full, arc)
                            if os.path.isfile(full):
                                task.progress(os.path.getsize(full), os.path.basename(full))
            else:
                with tarfile.open(archive_path, fmt) as tf:
                    for p in paths:
                        task.check()
                        tf.add(p, arcname=os.path.relpath(p, base_dir))
                        task.progress(tree_size(p), os.path.basename(p))
        except Cancelled:
            try:
                os.remove(archive_path)
            except OSError:
                pass
            raise
        except (OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
            task.errors.append(str(exc))

    return Task("Compactando", work, on_done)


def _walk_all(path):
    if os.path.isdir(path) and not os.path.islink(path):
        yield path
        for root, dirs, files in os.walk(path):
            for d in dirs:
                yield os.path.join(root, d)
            for f in files:
                yield os.path.join(root, f)
    else:
        yield path


def extract_task(archives, dest_dir, on_done=None):
    def work(task):
        task.total = len(archives)
        for arc in archives:
            task.check()
            base, _ = utils.split_ext(os.path.basename(arc))
            target = os.path.join(dest_dir, utils.unique_name(dest_dir, base, " (extraído)"))
            try:
                os.makedirs(target)
                _safe_extract(arc, target)
            except (OSError, shutil.ReadError, zipfile.BadZipFile, tarfile.TarError, ValueError) as exc:
                task.errors.append("%s: %s" % (os.path.basename(arc), exc))
            task.progress(1, os.path.basename(arc))

    return Task("Extraindo", work, on_done)


def _safe_extract(archive, target):
    """Extrai recusando caminhos que escapam da pasta de destino."""
    lower = archive.lower()
    real_target = os.path.realpath(target)

    def safe(name):
        dest = os.path.realpath(os.path.join(target, name))
        if not (dest == real_target or dest.startswith(real_target + os.sep)):
            raise ValueError("caminho inseguro no arquivo: %s" % name)

    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for n in zf.namelist():
                safe(n)
            zf.extractall(target)
    else:
        with tarfile.open(archive) as tf:
            members = tf.getmembers()
            for m in members:
                safe(m.name)
                if m.issym() or m.islnk():
                    safe(os.path.join(os.path.dirname(m.name), m.linkname))
                if m.isdev():
                    raise ValueError("arquivo de dispositivo recusado: %s" % m.name)
            if hasattr(tarfile, "data_filter"):
                tf.extractall(target, members=members, filter="data")
            else:
                tf.extractall(target, members=members)
