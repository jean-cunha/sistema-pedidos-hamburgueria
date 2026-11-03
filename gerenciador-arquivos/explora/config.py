"""Configuração do Explora: valores padrão, leitura e gravação em JSON.

Tudo que é personalizável mora aqui. O arquivo do usuário fica em
~/.config/explora/config.json; chaves ausentes (ex.: após uma atualização)
são preenchidas com o padrão ao carregar.
"""

import copy
import json
import os

from gi.repository import GLib

APP_ID = "io.github.explora"
APP_NAME = "Explora"
VERSION = "1.0.0"

CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "explora")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
CSS_FILE = os.path.join(CONFIG_DIR, "estilo.css")

# Ação -> atalho (formato do GTK: <Primary>, <Shift>, <Alt>, <Super>)
DEFAULT_KEYBINDINGS = {
    "win.back": "<Alt>Left",
    "win.forward": "<Alt>Right",
    "win.up": "<Alt>Up",
    "win.home": "<Alt>Home",
    "win.reload": "F5",
    "win.location": "<Primary>l",
    "win.search": "<Primary>f",
    "win.new-tab": "<Primary>t",
    "win.close-tab": "<Primary>w",
    "win.next-tab": "<Primary>Page_Down",
    "win.prev-tab": "<Primary>Page_Up",
    "win.new-window": "<Primary>n",
    "win.new-folder": "<Primary><Shift>n",
    "win.new-file": "<Primary><Alt>n",
    "win.copy": "<Primary>c",
    "win.cut": "<Primary>x",
    "win.paste": "<Primary>v",
    "win.copy-path": "<Primary><Shift>c",
    "win.select-all": "<Primary>a",
    "win.rename": "F2",
    "win.trash": "Delete",
    "win.delete": "<Shift>Delete",
    "win.toggle-hidden": "<Primary>h",
    "win.view-list": "<Primary>1",
    "win.view-grid": "<Primary>2",
    "win.zoom-in": "<Primary>plus",
    "win.zoom-out": "<Primary>minus",
    "win.toggle-sidebar": "F9",
    "win.dual-pane": "F3",
    "win.switch-pane": "<Primary>Tab",
    "win.terminal": "F4",
    "win.properties": "<Alt>Return",
    "win.preferences": "<Primary>comma",
    "win.bookmark": "<Primary>d",
}

ACTION_LABELS = {
    "win.back": "Voltar",
    "win.forward": "Avançar",
    "win.up": "Pasta acima",
    "win.home": "Pasta pessoal",
    "win.reload": "Recarregar",
    "win.location": "Digitar endereço",
    "win.search": "Pesquisar",
    "win.new-tab": "Nova aba",
    "win.close-tab": "Fechar aba",
    "win.next-tab": "Próxima aba",
    "win.prev-tab": "Aba anterior",
    "win.new-window": "Nova janela",
    "win.new-folder": "Nova pasta",
    "win.new-file": "Novo arquivo vazio",
    "win.copy": "Copiar",
    "win.cut": "Recortar",
    "win.paste": "Colar",
    "win.copy-path": "Copiar caminho",
    "win.select-all": "Selecionar tudo",
    "win.rename": "Renomear",
    "win.trash": "Mover para a lixeira",
    "win.delete": "Excluir permanentemente",
    "win.toggle-hidden": "Mostrar/ocultar ocultos",
    "win.view-list": "Visualizar em lista",
    "win.view-grid": "Visualizar em grade",
    "win.zoom-in": "Aumentar ícones",
    "win.zoom-out": "Diminuir ícones",
    "win.toggle-sidebar": "Mostrar/ocultar barra lateral",
    "win.dual-pane": "Painel duplo",
    "win.switch-pane": "Alternar painel ativo",
    "win.terminal": "Abrir terminal aqui",
    "win.properties": "Propriedades",
    "win.preferences": "Preferências",
    "win.bookmark": "Adicionar aos favoritos",
}

# Botões que podem aparecer na barra de ferramentas.
TOOLBAR_BUTTONS = {
    "back": ("go-previous-symbolic", "Voltar", "win.back"),
    "forward": ("go-next-symbolic", "Avançar", "win.forward"),
    "up": ("go-up-symbolic", "Pasta acima", "win.up"),
    "home": ("go-home-symbolic", "Pasta pessoal", "win.home"),
    "reload": ("view-refresh-symbolic", "Recarregar", "win.reload"),
    "new-folder": ("folder-new-symbolic", "Nova pasta", "win.new-folder"),
    "new-tab": ("tab-new-symbolic", "Nova aba", "win.new-tab"),
    "search": ("edit-find-symbolic", "Pesquisar", "win.search"),
    "view": ("view-grid-symbolic", "Alternar lista/grade", "win.toggle-view"),
    "hidden": ("view-reveal-symbolic", "Mostrar ocultos", "win.toggle-hidden"),
    "dual": ("view-dual-symbolic", "Painel duplo", "win.dual-pane"),
    "sidebar": ("view-sidebar-start-symbolic", "Barra lateral", "win.toggle-sidebar"),
    "terminal": ("utilities-terminal-symbolic", "Terminal aqui", "win.terminal"),
    "copy": ("edit-copy-symbolic", "Copiar", "win.copy"),
    "cut": ("edit-cut-symbolic", "Recortar", "win.cut"),
    "paste": ("edit-paste-symbolic", "Colar", "win.paste"),
    "trash": ("user-trash-symbolic", "Mover para a lixeira", "win.trash"),
    "properties": ("document-properties-symbolic", "Propriedades", "win.properties"),
    "menu": ("open-menu-symbolic", "Menu", None),
}

DEFAULT_TOOLBAR = [
    {"id": "back", "side": "left", "visible": True},
    {"id": "forward", "side": "left", "visible": True},
    {"id": "up", "side": "left", "visible": True},
    {"id": "home", "side": "left", "visible": False},
    {"id": "reload", "side": "left", "visible": False},
    {"id": "search", "side": "right", "visible": True},
    {"id": "view", "side": "right", "visible": True},
    {"id": "new-folder", "side": "right", "visible": False},
    {"id": "new-tab", "side": "right", "visible": False},
    {"id": "hidden", "side": "right", "visible": False},
    {"id": "dual", "side": "right", "visible": False},
    {"id": "sidebar", "side": "right", "visible": False},
    {"id": "terminal", "side": "right", "visible": False},
    {"id": "copy", "side": "right", "visible": False},
    {"id": "cut", "side": "right", "visible": False},
    {"id": "paste", "side": "right", "visible": False},
    {"id": "trash", "side": "right", "visible": False},
    {"id": "properties", "side": "right", "visible": False},
    {"id": "menu", "side": "right", "visible": True},
]

DEFAULT_CUSTOM_ACTIONS = [
    {
        "name": "Calcular SHA-256",
        "command": "sha256sum %N",
        "applies": "files",
        "extensions": "",
        "output": "dialog",
        "enabled": True,
    },
    {
        "name": "Executar no terminal",
        "command": "bash %f",
        "applies": "files",
        "extensions": "sh",
        "output": "terminal",
        "enabled": True,
    },
    {
        "name": "Abrir no VS Code",
        "command": "code %F",
        "applies": "all",
        "extensions": "",
        "output": "none",
        "enabled": False,
    },
    {
        "name": "Listar conteúdo (ls -la)",
        "command": "ls -la %d",
        "applies": "background",
        "extensions": "",
        "output": "dialog",
        "enabled": False,
    },
]

# applies: files | folders | items (arquivos e pastas) | background (fundo) | all
APPLIES_LABELS = {
    "files": "Somente arquivos",
    "folders": "Somente pastas",
    "items": "Arquivos e pastas",
    "background": "Fundo da pasta (nada selecionado)",
    "all": "Sempre",
}
OUTPUT_LABELS = {
    "none": "Executar em silêncio",
    "dialog": "Mostrar a saída numa janela",
    "terminal": "Executar num terminal",
}

DEFAULTS = {
    # Aparência
    "theme": "sistema",
    "accent_color": "",
    "font": "",
    "corner_radius": 6,
    "background_image": "",
    "custom_css_enabled": True,
    "use_headerbar": True,
    "show_button_labels": False,
    # Visualização
    "default_view": "list",
    "list_icon_size": 24,
    "grid_icon_size": 64,
    "grid_item_width": 110,
    "sidebar_icon_size": 16,
    "row_padding": 3,
    "show_hidden": False,
    "folders_first": True,
    "sort_by": "name",
    "sort_desc": False,
    "single_click": False,
    "show_thumbnails": True,
    "thumbnail_max_mb": 20,
    "date_format": "%d/%m/%Y %H:%M",
    "size_units": "si",
    "list_columns": {
        "size": True,
        "type": True,
        "modified": True,
        "permissions": False,
        "owner": False,
    },
    "zebra_rows": False,
    # Layout
    "show_sidebar": True,
    "sidebar_position": "left",
    "sidebar_width": 210,
    "sidebar_sections": {
        "places": True,
        "bookmarks": True,
        "devices": True,
        "other": True,
    },
    "show_statusbar": True,
    "tab_position": "top",
    "always_show_tabs": False,
    "pathbar_style": "buttons",
    "dual_pane": False,
    "dual_pane_orientation": "horizontal",
    "start_folder": "",
    "show_archive_actions": True,
    # Comportamento
    "confirm_trash": False,
    "confirm_delete": True,
    "terminal_command": "x-terminal-emulator",
    # Janela
    "window_width": 1100,
    "window_height": 700,
    "window_maximized": False,
    # Listas
    "toolbar": DEFAULT_TOOLBAR,
    "keybindings": DEFAULT_KEYBINDINGS,
    "custom_actions": DEFAULT_CUSTOM_ACTIONS,
}

DEFAULT_CSS = """/* CSS personalizado do Explora.
 * Este arquivo é aplicado por cima do tema escolhido, então tudo aqui vence.
 * Classes disponíveis:
 *   .explora-window     janela inteira
 *   .explora-toolbar    barra de ferramentas / título
 *   .explora-sidebar    barra lateral
 *   .explora-view       área dos arquivos (treeview / iconview)
 *   .explora-statusbar  barra de status
 *   .explora-pathbar    barra de caminho
 *   .explora-menu       menus de contexto
 *
 * Exemplos (tire o comentário para testar):
 *
 * .explora-sidebar { background-color: #1e1e2e; }
 * .explora-view treeview { font-family: "JetBrains Mono"; }
 * .explora-pathbar button { border-radius: 999px; }
 */
"""


def _merge(defaults, user):
    """Mescla recursivamente: chaves do usuário vencem, faltantes vêm do padrão."""
    if not isinstance(defaults, dict) or not isinstance(user, dict):
        return copy.deepcopy(user)
    result = copy.deepcopy(defaults)
    for key, value in user.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class Config:
    def __init__(self, path=CONFIG_FILE):
        self.path = path
        self.data = copy.deepcopy(DEFAULTS)
        self._listeners = []
        self.load()

    # -- acesso -------------------------------------------------------------
    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value, save=True, notify=True):
        self.data[key] = value
        if save:
            self.save()
        if notify:
            self.notify(key)

    def connect(self, callback):
        """callback(key) é chamado sempre que algo muda."""
        self._listeners.append(callback)

    def disconnect(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def notify(self, key=None):
        for cb in list(self._listeners):
            try:
                cb(key)
            except Exception as exc:  # um ouvinte quebrado não derruba os outros
                print("Explora: erro ao aplicar configuração:", exc)

    # -- persistência ---------------------------------------------------------
    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as fh:
                    user = json.load(fh)
                self.data = _merge(DEFAULTS, user)
                self._fix_lists()
            except (OSError, ValueError) as exc:
                print("Explora: configuração inválida, usando padrões:", exc)
                self.data = copy.deepcopy(DEFAULTS)
        if not os.path.exists(CSS_FILE):
            try:
                os.makedirs(CONFIG_DIR, exist_ok=True)
                with open(CSS_FILE, "w", encoding="utf-8") as fh:
                    fh.write(DEFAULT_CSS)
            except OSError:
                pass

    def _fix_lists(self):
        # Botões novos (de versões futuras) entram ocultos no fim da barra.
        known = {item.get("id") for item in self.data["toolbar"]}
        for item in DEFAULT_TOOLBAR:
            if item["id"] not in known:
                extra = dict(item)
                extra["visible"] = False
                self.data["toolbar"].append(extra)
        self.data["toolbar"] = [
            t for t in self.data["toolbar"] if t.get("id") in TOOLBAR_BUTTONS
        ]

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as exc:
            print("Explora: não foi possível salvar a configuração:", exc)

    def reset(self):
        self.data = copy.deepcopy(DEFAULTS)
        self.save()
        self.notify(None)

    def import_from(self, path):
        with open(path, encoding="utf-8") as fh:
            user = json.load(fh)
        self.data = _merge(DEFAULTS, user)
        self._fix_lists()
        self.save()
        self.notify(None)

    def export_to(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2, ensure_ascii=False)
