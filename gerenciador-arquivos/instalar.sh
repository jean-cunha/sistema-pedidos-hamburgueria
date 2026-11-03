#!/bin/sh
# Instala o Explora só para o usuário atual (não precisa de sudo).
#   ./instalar.sh            instala
#   ./instalar.sh --padrao   instala e define como gerenciador de pastas padrão
set -e

ORIGEM="$(cd "$(dirname "$0")" && pwd)"
DESTINO="$HOME/.local/share/explora"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
DESKTOP_ID="io.github.explora.desktop"

if ! python3 -c "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk" 2>/dev/null; then
    echo "Faltam as bibliotecas GTK para Python. Instale com:"
    echo "  sudo apt install python3-gi gir1.2-gtk-3.0"
    exit 1
fi

mkdir -p "$DESTINO" "$BIN" "$APPS"
rm -rf "$DESTINO/explora"
cp -r "$ORIGEM/explora" "$DESTINO/"
find "$DESTINO" -name "__pycache__" -type d -prune -exec rm -rf {} +

cat > "$BIN/explora" <<EOF
#!/bin/sh
PYTHONPATH="$DESTINO\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m explora "\$@"
EOF
chmod +x "$BIN/explora"

cat > "$APPS/$DESKTOP_ID" <<EOF
[Desktop Entry]
Type=Application
Name=Explora
GenericName=Gerenciador de arquivos
Comment=Gerenciador de arquivos personalizável
Exec=$BIN/explora %U
Icon=system-file-manager
Terminal=false
StartupNotify=true
StartupWMClass=explora
Categories=GTK;Utility;Core;FileManager;System;
MimeType=inode/directory;
Keywords=pasta;arquivos;explorador;folder;files;
Actions=nova-janela;

[Desktop Action nova-janela]
Name=Nova janela
Exec=$BIN/explora
EOF

update-desktop-database "$APPS" 2>/dev/null || true

if [ "$1" = "--padrao" ]; then
    xdg-mime default "$DESKTOP_ID" inode/directory
    echo "Explora definido como padrão para abrir pastas."
fi

echo "Explora instalado. Procure por \"Explora\" no menu ou rode: explora"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "Obs.: $BIN não está no PATH; o atalho do menu funciona mesmo assim." ;;
esac
