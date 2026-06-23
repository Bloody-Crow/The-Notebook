# main.py — Application entry point.
# Run with: python -m the_notebook   or   the-notebook

import sys
import logging

from PyQt6.QtWidgets import QApplication, QDialog
from PyQt6.QtCore import Qt

from .config import load_config, init_directories, setup_logging
from .crypto import crypto
from .dialogs import LanguageDialog, PasswordPromptDialog
from .main_window import JournalApp

logger = logging.getLogger(__name__)


def main():
    # Phase 1: Initialize directories and logging FIRST.
    init_directories()
    setup_logging()
    logger.info("The Notebook starting up (v1.4.0)")

    app = QApplication(sys.argv)
    app.setApplicationName("The Notebook")
    app.setApplicationVersion("1.4.0")

    # Step 1: Unlock encryption if a password is set
    cfg = load_config()
    if cfg.get('salt'):
        p_dialog = PasswordPromptDialog(cfg['salt'])
        if p_dialog.exec() != QDialog.DialogCode.Accepted or not p_dialog.success:
            logger.info("User cancelled password prompt — exiting")
            sys.exit(0)

    # Step 2: Choose language
    lang_dialog = LanguageDialog()
    if lang_dialog.exec() != QDialog.DialogCode.Accepted:
        sys.exit(0)

    # Step 3: Apply RTL layout if Persian was chosen
    from .i18n import CURRENT_LANG
    if CURRENT_LANG == 'fa':
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    # Step 4: Launch the main window
    window = JournalApp()
    window.show()
    logger.info("Main window shown — entering event loop")
    exit_code = app.exec()
    logger.info("Exiting with code %d", exit_code)
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
