"""Ponto de entrada: python3 -m explora [pasta ...]"""

import signal
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")


def main():
    from .app import ExploraApp

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = ExploraApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
