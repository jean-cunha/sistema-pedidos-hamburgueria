#!/bin/sh
# Remove o Explora. A configuração (~/.config/explora) é mantida, a menos que
# você passe --tudo.
set -e

DESKTOP_ID="io.github.explora.desktop"
rm -rf "$HOME/.local/share/explora"
rm -f "$HOME/.local/bin/explora" "$HOME/.local/share/applications/$DESKTOP_ID"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

if [ "$(xdg-mime query default inode/directory 2>/dev/null)" = "$DESKTOP_ID" ]; then
    xdg-mime default org.gnome.Nautilus.desktop inode/directory
    echo "Pastas voltam a abrir no gerenciador original (Nautilus)."
fi

if [ "$1" = "--tudo" ]; then
    rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/explora"
    echo "Configuração removida."
fi
echo "Explora desinstalado."
