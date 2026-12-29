"""The start of the packaged program (PyInstaller): Datakrator in a window of its own."""
import sys

from datakrator.desktop import main

if __name__ == "__main__":
    sys.exit(main())
