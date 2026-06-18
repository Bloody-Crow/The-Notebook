# main.py — Application entry point.
# Run this file to start The Notebook: python main.py

import sys
from PyQt6.QtWidgets import QApplication, QDialog
from PyQt6.QtCore import Qt

from config import load_config
from crypto import crypto
from dialogs import LanguageDialog, PasswordPromptDialog
from main_window import JournalApp


def main():
    app = QApplication(sys.argv)

    # Step 1: Unlock encryption if a password is set
    cfg = load_config()
    if cfg.get('salt'):
        p_dialog = PasswordPromptDialog(cfg['salt'])
        if p_dialog.exec() != QDialog.DialogCode.Accepted or not p_dialog.success:
            sys.exit(0)

    # Step 2: Choose language
    lang_dialog = LanguageDialog()
    if lang_dialog.exec() != QDialog.DialogCode.Accepted:
        sys.exit(0)

    # Step 3: Apply RTL layout if Persian was chosen
    from i18n import CURRENT_LANG
    if CURRENT_LANG == 'fa':
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    # Step 4: Launch the main window
    window = JournalApp()
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()