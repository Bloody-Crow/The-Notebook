"""
Top-level launcher for building and running The Notebook.

The real entry point lives inside the ``the_notebook`` package
(``the_notebook.main``). That module uses relative imports (``from .config
import ...``), so it must be executed as part of the package rather than as a
standalone script.

PyInstaller freezes the script given on its command line as the top-level
``__main__``. Pointing it directly at ``the_notebook/main.py`` makes that file
run with no parent package, which fails with:

    ImportError: attempted relative import with no known parent package

This launcher is a plain top-level script that imports the entry point with an
absolute import, so the package context is preserved when the app is frozen.

Run from source:       python run.py
Build with PyInstaller (see .github/workflows/release.yml):
    pyinstaller --onefile --windowed --noconfirm --name TheNotebook \
        --collect-all PyQt6 --collect-all matplotlib --collect-all holidays \
        --collect-submodules the_notebook run.py
"""

from the_notebook.main import main


if __name__ == "__main__":
    main()
