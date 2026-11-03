"""Temas embutidos e geração do CSS aplicado à janela."""

from string import Template

from gi.repository import Gdk, Gtk, Pango

# Cada tema é uma paleta. "sistema" não sobrescreve cores: usa o tema do GTK.
THEMES = {
    "sistema": None,
    "claro": {
        "label": "Claro",
        "bg": "#f6f6f7", "fg": "#2e3436",
        "header_bg": "#ececee", "sidebar_bg": "#efeff1", "sidebar_fg": "#2e3436",
        "view_bg": "#ffffff", "view_fg": "#2e3436",
        "accent": "#15a6f0", "accent_fg": "#ffffff", "border": "#d6d6da",
        "alt_row": "#f7f8fa",
    },
    "escuro": {
        "label": "Escuro",
        "bg": "#242424", "fg": "#eeeeee",
        "header_bg": "#2d2d2d", "sidebar_bg": "#2a2a2a", "sidebar_fg": "#dddddd",
        "view_bg": "#1e1e1e", "view_fg": "#eeeeee",
        "accent": "#3584e4", "accent_fg": "#ffffff", "border": "#3a3a3a",
        "alt_row": "#232323",
    },
    "zorin-azul": {
        "label": "Azul (estilo Zorin)",
        "bg": "#f2f5f8", "fg": "#25303b",
        "header_bg": "#e6ecf2", "sidebar_bg": "#e9eff5", "sidebar_fg": "#25303b",
        "view_bg": "#ffffff", "view_fg": "#25303b",
        "accent": "#15a6f0", "accent_fg": "#ffffff", "border": "#cdd7e1",
        "alt_row": "#f5f8fb",
    },
    "nord": {
        "label": "Nord",
        "bg": "#2e3440", "fg": "#eceff4",
        "header_bg": "#3b4252", "sidebar_bg": "#3b4252", "sidebar_fg": "#e5e9f0",
        "view_bg": "#2e3440", "view_fg": "#eceff4",
        "accent": "#88c0d0", "accent_fg": "#2e3440", "border": "#434c5e",
        "alt_row": "#323846",
    },
    "dracula": {
        "label": "Dracula",
        "bg": "#282a36", "fg": "#f8f8f2",
        "header_bg": "#21222c", "sidebar_bg": "#21222c", "sidebar_fg": "#f8f8f2",
        "view_bg": "#282a36", "view_fg": "#f8f8f2",
        "accent": "#bd93f9", "accent_fg": "#282a36", "border": "#44475a",
        "alt_row": "#2c2e3b",
    },
    "gruvbox": {
        "label": "Gruvbox",
        "bg": "#282828", "fg": "#ebdbb2",
        "header_bg": "#32302f", "sidebar_bg": "#32302f", "sidebar_fg": "#ebdbb2",
        "view_bg": "#282828", "view_fg": "#ebdbb2",
        "accent": "#d79921", "accent_fg": "#282828", "border": "#504945",
        "alt_row": "#2c2c2c",
    },
    "solarizado": {
        "label": "Solarizado claro",
        "bg": "#fdf6e3", "fg": "#586e75",
        "header_bg": "#eee8d5", "sidebar_bg": "#eee8d5", "sidebar_fg": "#586e75",
        "view_bg": "#fdf6e3", "view_fg": "#586e75",
        "accent": "#268bd2", "accent_fg": "#fdf6e3", "border": "#ddd6c1",
        "alt_row": "#f7f0dc",
    },
    "floresta": {
        "label": "Floresta",
        "bg": "#1f2a24", "fg": "#e3efe6",
        "header_bg": "#25332b", "sidebar_bg": "#25332b", "sidebar_fg": "#d5e6da",
        "view_bg": "#1b241f", "view_fg": "#e3efe6",
        "accent": "#5fb878", "accent_fg": "#10170f", "border": "#33463b",
        "alt_row": "#1f2924",
    },
    "rosa": {
        "label": "Rosa",
        "bg": "#fff5f8", "fg": "#4a2a36",
        "header_bg": "#fbe4ec", "sidebar_bg": "#fbe9ef", "sidebar_fg": "#4a2a36",
        "view_bg": "#ffffff", "view_fg": "#4a2a36",
        "accent": "#e0598b", "accent_fg": "#ffffff", "border": "#f0cdd9",
        "alt_row": "#fff8fa",
    },
    "alto-contraste": {
        "label": "Alto contraste",
        "bg": "#000000", "fg": "#ffffff",
        "header_bg": "#000000", "sidebar_bg": "#000000", "sidebar_fg": "#ffffff",
        "view_bg": "#000000", "view_fg": "#ffffff",
        "accent": "#ffff00", "accent_fg": "#000000", "border": "#ffffff",
        "alt_row": "#111111",
    },
}


def zebra_rgba(cfg):
    """Cor das linhas alternadas (desenhada pela própria lista)."""
    rgba = Gdk.RGBA()
    palette = THEMES.get(cfg["theme"])
    if palette:
        rgba.parse(palette["alt_row"])
    else:
        rgba.parse("rgba(128,128,128,0.08)")
    return rgba


def theme_label(key):
    if key == "sistema":
        return "Sistema (tema do Zorin/GTK)"
    return THEMES[key]["label"]


_PALETTE_CSS = Template("""
.explora-window, .explora-window .background { background-color: $bg; color: $fg; }
.explora-window headerbar, .explora-toolbar {
  background-image: none; background-color: $header_bg; color: $fg;
  border-color: $border; box-shadow: none;
}
.explora-window headerbar button, .explora-toolbar button,
.explora-window headerbar .title, .explora-window headerbar label {
  color: $fg; text-shadow: none; -gtk-icon-shadow: none;
}
.explora-window headerbar button, .explora-toolbar button {
  background-image: none; background-color: transparent; border-color: transparent; box-shadow: none;
}
.explora-window headerbar button:hover, .explora-toolbar button:hover {
  background-color: alpha($fg, 0.10);
}
.explora-window headerbar button:checked, .explora-toolbar button:checked,
.explora-window headerbar button:active, .explora-toolbar button:active {
  background-color: alpha($accent, 0.30);
}
.explora-window headerbar button:disabled, .explora-toolbar button:disabled { color: alpha($fg, 0.35); }
.explora-sidebar, .explora-sidebar list, .explora-sidebar row, .explora-sidebar viewport {
  background-color: $sidebar_bg; color: $sidebar_fg;
}
.explora-sidebar row:hover { background-color: alpha($sidebar_fg, 0.08); }
.explora-sidebar row:selected, .explora-sidebar row:selected label { background-color: $accent; color: $accent_fg; }
.explora-sidebar button { color: $sidebar_fg; }
.explora-view, .explora-view treeview, .explora-view iconview, .explora-view viewport,
.explora-view .view { background-color: $view_bg; color: $view_fg; }
.explora-view treeview:selected, .explora-view iconview:selected,
.explora-view .view:selected { background-color: $accent; color: $accent_fg; }
.explora-view treeview.view:hover { background-color: alpha($view_fg, 0.05); }
.explora-view treeview header button {
  background-image: none; background-color: $header_bg; color: alpha($fg, 0.85);
  border-color: $border; box-shadow: none; text-shadow: none;
}
.explora-view .explora-message { color: alpha($view_fg, 0.6); }
.explora-statusbar { background-color: $header_bg; color: alpha($fg, 0.8); border-top: 1px solid $border; }
.explora-window entry {
  background-image: none; background-color: $view_bg; color: $view_fg;
  border-color: $border; box-shadow: none;
}
.explora-window entry:focus { border-color: $accent; }
.explora-window entry selection { background-color: $accent; color: $accent_fg; }
.explora-window notebook, .explora-window notebook > header, .explora-window notebook > stack {
  background-color: $bg; border-color: $border;
}
.explora-window notebook > header tab { color: alpha($fg, 0.7); }
.explora-window notebook > header tab:checked { color: $fg; box-shadow: inset 0 -3px $accent; }
.explora-window notebook > header tab button { color: $fg; background: transparent; border: none; box-shadow: none; }
.explora-window paned > separator { background-color: $border; }
.explora-window searchbar, .explora-window searchbar > revealer > box,
.explora-window infobar, .explora-window .explora-progress {
  background-image: none; background-color: $header_bg; color: $fg; border-color: $border;
}
.explora-window progressbar progress { background-color: $accent; border-color: $accent; }
.explora-window checkbutton check:checked, .explora-window switch:checked { background-color: $accent; }
.explora-window scrollbar { background-color: transparent; border: none; }
.explora-window scrollbar slider { background-color: alpha($fg, 0.35); }
menu.explora-menu, .explora-menu menu, popover.explora-menu, .explora-window popover {
  background-color: $view_bg; color: $view_fg; border-color: $border;
}
menu.explora-menu menuitem:hover { background-color: $accent; color: $accent_fg; }
menu.explora-menu menuitem:hover label, menu.explora-menu menuitem:hover accelerator { color: $accent_fg; }
""")

_ACCENT_ONLY_CSS = Template("""
.explora-sidebar row:selected, .explora-sidebar row:selected label,
.explora-view treeview:selected, .explora-view iconview:selected,
.explora-view .view:selected { background-color: $accent; color: $accent_fg; }
.explora-window notebook > header tab:checked { box-shadow: inset 0 -3px $accent; }
.explora-window progressbar progress { background-color: $accent; border-color: $accent; }
menu.explora-menu menuitem:hover { background-color: $accent; color: $accent_fg; }
menu.explora-menu menuitem:hover label { color: $accent_fg; }
""")


def _contrast_fg(hex_color):
    """Branco ou preto, o que tiver mais contraste com a cor dada."""
    rgba = Gdk.RGBA()
    if not rgba.parse(hex_color):
        return "#ffffff"
    lum = 0.2126 * rgba.red + 0.7152 * rgba.green + 0.0722 * rgba.blue
    return "#111111" if lum > 0.6 else "#ffffff"


def _font_css(font):
    if not font:
        return ""
    desc = Pango.FontDescription.from_string(font)
    parts = []
    family = desc.get_family()
    if family:
        parts.append('font-family: "%s";' % family.replace('"', ""))
    size = desc.get_size()
    if size:
        unit = "px" if desc.get_size_is_absolute() else "pt"
        parts.append("font-size: %g%s;" % (size / Pango.SCALE, unit))
    weight = desc.get_weight()
    if weight != Pango.Weight.NORMAL:
        parts.append("font-weight: %d;" % int(weight))
    style = desc.get_style()
    if style == Pango.Style.ITALIC:
        parts.append("font-style: italic;")
    if not parts:
        return ""
    body = " ".join(parts)
    return ".explora-window, .explora-window *, menu.explora-menu, menu.explora-menu * { %s }\n" % body


def build_css(cfg):
    """Gera o CSS completo para a configuração atual."""
    css = []
    palette = THEMES.get(cfg["theme"])
    accent = cfg["accent_color"]
    if palette:
        values = dict(palette)
        if accent:
            values["accent"] = accent
            values["accent_fg"] = _contrast_fg(accent)
        css.append(_PALETTE_CSS.substitute(values))
    elif accent:
        css.append(_ACCENT_ONLY_CSS.substitute(accent=accent, accent_fg=_contrast_fg(accent)))

    radius = int(cfg["corner_radius"])
    css.append(
        ".explora-window button, .explora-window entry, menu.explora-menu,"
        " .explora-window popover, .explora-sidebar row { border-radius: %dpx; }\n" % radius
    )
    css.append(".explora-sidebar row { margin: 1px 6px; }\n")
    css.append(".explora-sidebar .explora-section { font-weight: bold; font-size: smaller; opacity: 0.65; }\n")
    css.append(".explora-pathbar button { padding-left: 8px; padding-right: 8px; }\n")
    css.append(".explora-pathbar button.explora-current { font-weight: bold; }\n")
    css.append(".explora-statusbar { padding: 3px 10px; }\n")
    css.append(".explora-message { font-size: larger; }\n")
    css.append(".explora-inactive-pane { opacity: 0.82; }\n")

    bg = cfg["background_image"]
    if bg:
        safe = bg.replace("\\", "\\\\").replace('"', '\\"')
        css.append(
            '.explora-view treeview.view, .explora-view iconview {'
            ' background-image: url("file://%s"); background-size: cover;'
            ' background-position: center; background-repeat: no-repeat; }\n' % safe
        )
    css.append(_font_css(cfg["font"]))
    return "".join(css)


class StyleManager:
    """Mantém dois provedores: o do tema (gerado) e o CSS do usuário."""

    def __init__(self, cfg, css_file):
        self.cfg = cfg
        self.css_file = css_file
        screen = Gdk.Screen.get_default()
        self.theme_provider = Gtk.CssProvider()
        self.user_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            screen, self.theme_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        Gtk.StyleContext.add_provider_for_screen(
            screen, self.user_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
        )
        self.last_error = None
        self.apply()

    def apply(self):
        settings = Gtk.Settings.get_default()
        palette = THEMES.get(self.cfg["theme"])
        if palette is not None:
            # Temas escuros pedem a variante escura do GTK para widgets não cobertos.
            dark = _contrast_fg(palette["bg"]) == "#ffffff"
            settings.set_property("gtk-application-prefer-dark-theme", dark)
        else:
            settings.reset_property("gtk-application-prefer-dark-theme")
        try:
            self.theme_provider.load_from_data(build_css(self.cfg).encode("utf-8"))
        except Exception as exc:
            print("Explora: erro no CSS do tema:", exc)
        self.load_user_css()

    def load_user_css(self):
        self.last_error = None
        data = ""
        if self.cfg["custom_css_enabled"]:
            try:
                with open(self.css_file, encoding="utf-8") as fh:
                    data = fh.read()
            except OSError:
                data = ""
        try:
            self.user_provider.load_from_data(data.encode("utf-8"))
        except Exception as exc:
            self.last_error = str(exc)
            self.user_provider.load_from_data(b"")
        return self.last_error
