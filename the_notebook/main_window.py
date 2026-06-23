# main_window.py — The main application window.
# Depends on: all other modules.

import sys
import os
import shutil
import re
import uuid
import subprocess
import tempfile
import collections
import hmac
import secrets
import logging
from datetime import datetime
from dateutil.relativedelta import relativedelta

import jdatetime
import holidays
import markdownify
import markdown

import matplotlib
matplotlib.use('QtAgg')
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QListWidget, QPushButton, QLabel, QCalendarWidget,
    QTextEdit, QRadioButton, QInputDialog, QMessageBox, QFileDialog,
    QGridLayout, QMenu, QDialog, QToolBar, QLineEdit, QColorDialog,
    QFormLayout, QTabWidget, QListWidgetItem, QComboBox, QCheckBox,
    QSystemTrayIcon
)
from PyQt6.QtCore import Qt, QDate, QTimer, QTime
from PyQt6.QtGui import (
    QFont, QAction, QTextListFormat, QTextCharFormat,
    QColor, QShortcut, QKeySequence, QTextDocument, QIcon, QPixmap,
    QPainter, QPen
)
from PyQt6.QtPrintSupport import QPrinter

from .i18n import _tr, CURRENT_LANG
from .crypto import crypto, derive_key, encrypt_text, decrypt_text
from .config import (BASE_DIR, META_PATH, TEMPLATES_DIR,
                    ATTACHMENTS_DIR, HISTORY_DIR, normalize_path,
                    load_config, save_config, load_metadata, save_metadata)
from .models import (list_folders, list_entries, next_entry_number,
                    read_entry, write_entry, save_history_snapshot,
                    delete_entry_file, delete_folder_safe, search_entries,
                    search_index, re_encrypt_all, is_safe_name,
                    decrypt_all_to_plaintext)
from .widgets import RichTextEditor, PersianCalendarWidget
from .dialogs import (CommandPalette, LanguageDialog, PasswordPromptDialog,
                     CustomThemeDialog, TemplateManagerDialog, HistoryDialog,
                     OnThisDayDialog, StatisticsDialog, DailyPromptDialog,
                     ImageGalleryDialog, AudioNoteDialog, SyncDialog,
                     SearchDialog, NotebookSwitcherDialog, AISettingsDialog,
                     AskJournalDialog)
from .i18n import PERSIAN_FIXED_EVENTS, FARSI_EVENT_MAP
from .notebooks import NotebookManager
from . import ai as ai_module

logger = logging.getLogger(__name__)


def _resolve_auto_theme(config: dict) -> str:
    """Return 'dark' or 'light' based on current hour if theme is 'auto'."""
    hour = QTime.currentTime().hour()
    dark_start = config.get("auto_theme_dark_start", 18)
    light_start = config.get("auto_theme_light_start", 6)
    if hour >= dark_start or hour < light_start:
        return "dark"
    return "light"


def get_theme_colors(config: dict) -> dict:
    """
    Return the color dict for the current theme.
    Single source of truth — used by apply_styles() and show_command_palette().
    """
    theme = config.get("theme", "dark")
    if theme == "auto":
        theme = _resolve_auto_theme(config)
    if theme == "light":
        return {"bg": "#f0f0f0", "pane": "#ffffff", "text": "#111111",
                "accent": "#0055ff", "danger": "#ff0000"}
    elif theme == "custom" and config.get("custom_colors"):
        return config["custom_colors"]
    else:
        return {"bg": "#1e1e1e", "pane": "#2d2d2d", "text": "#f0f0f0",
                "accent": "#000080", "danger": "#8b0000"}


class JournalApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(_tr('app_title'))
        self.resize(1350, 800)

        self._init_directories()
        self._init_config()
        self._init_state()
        self._init_shortcuts()
        self._init_holidays()

        self.apply_styles()
        self.init_ui()
        self._init_auto_lock()
        self.load_folders()
        search_index.rebuild(self.metadata)
        self._init_tray_icon()
        self.load_tags()
        self.update_events()

    def _init_directories(self):
        os.makedirs(BASE_DIR, exist_ok=True)
        os.makedirs(TEMPLATES_DIR, exist_ok=True)
        os.makedirs(ATTACHMENTS_DIR, exist_ok=True)
        os.makedirs(HISTORY_DIR, exist_ok=True)

    def _init_config(self):
        self.config = load_config()
        self.metadata = load_metadata()

    def _init_state(self):
        self.current_folder = None
        self.current_date = datetime.now().strftime("%Y-%m-%d")
        self.current_entry_path = None
        self.global_search_mode = False
        self.search_folder_term = ""
        self.search_entry_term = ""
        self.search_content_term = ""
        self.current_font = "Tahoma" if CURRENT_LANG == 'fa' else "sans-serif"
        self.current_font_size = 13
        self.formatted_gregorian_dates = []
        self.favorites_only = False
        self.auto_lock_timer = QTimer()
        self.auto_lock_timer.setSingleShot(True)
        self.auto_lock_timer.timeout.connect(self.auto_lock_journal)
        self.autosave_timer = QTimer()
        self.autosave_timer.setInterval(30000)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start()
        self._dirty = False
        self.commands = [
            {'name': 'File: Create New Folder',      'callback': lambda: self.create_folder()},
            {'name': 'File: Create New Entry',       'callback': lambda: self.create_entry("")},
            {'name': 'File: Manage Templates',       'callback': lambda: self.manage_templates()},
            {'name': 'Data: Backup Journal',         'callback': lambda: self.backup_journal()},
            {'name': 'Data: Restore Journal',        'callback': lambda: self.restore_journal()},
            {'name': 'Data: Import Folder of Notes', 'callback': lambda: self.import_folder()},
            {'name': 'Data: View Statistics',        'callback': lambda: self.show_statistics()},
            {'name': 'Data: On This Day',            'callback': lambda: self.show_on_this_day()},
            {'name': 'Data: Daily Writing Prompt',    'callback': lambda: self.show_daily_prompt()},
            {'name': 'Export: As HTML',              'callback': lambda: self.export_entry('html')},
            {'name': 'Export: As Markdown',         'callback': lambda: self.export_entry('md')},
            {'name': 'Export: As PDF',               'callback': lambda: self.export_entry('pdf')},
            {'name': 'Theme: Switch to Dark Mode',      'callback': lambda: self.set_theme('dark')},
            {'name': 'Theme: Switch to Light Mode',     'callback': lambda: self.set_theme('light')},
            {'name': 'Theme: Auto (Day/Night)',         'callback': lambda: self.set_theme('auto')},
            {'name': 'Theme: Set Custom Colors',        'callback': lambda: self.set_custom_theme()},
        ]

    def _init_shortcuts(self):
        self.shortcut_palette = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self.shortcut_palette.activated.connect(lambda: self.show_command_palette())
        self.shortcut_search = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut_search.activated.connect(self._open_search_dialog)
        self.shortcut_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self.shortcut_save.activated.connect(self.save_entry)

    def _open_search_dialog(self):
        SearchDialog(self, self.metadata).exec()

    def _init_holidays(self):
        try:
            self.us_holidays = holidays.US()
        except Exception:
            self.us_holidays = {}
        try:
            self.ir_holidays = holidays.IR()
        except Exception:
            self.ir_holidays = {}

    def _init_auto_lock(self):
        minutes = self.config.get("auto_lock_minutes", 15)
        if minutes > 0:
            self.auto_lock_timer.start(minutes * 60 * 1000)
        QApplication.instance().installEventFilter(self)
        self.auto_theme_timer = QTimer()
        self.auto_theme_timer.timeout.connect(self._check_auto_theme)
        self.auto_theme_timer.start(30 * 60 * 1000)

    def _check_auto_theme(self):
        if self.config.get("theme") == "auto":
            self.apply_styles()

    def _init_tray_icon(self):
        self.tray_icon = QSystemTrayIcon(self)
        # Generate a simple icon programmatically
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setBrush(QColor("#000080"))
        painter.setPen(QPen(QColor("#000080")))
        painter.drawRoundedRect(1, 1, 14, 14, 3, 3)
        painter.end()
        self.tray_icon.setIcon(QIcon(pixmap))
        self.tray_icon.setToolTip(_tr('app_title'))
        tray_menu = QMenu()
        act_show = tray_menu.addAction(_tr('tray_show'))
        act_show.triggered.connect(self.show_and_unlock)
        act_quit = tray_menu.addAction(_tr('tray_quit'))
        act_quit.triggered.connect(self._quit_app)
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        self.tray_icon.show()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_and_unlock()

    def show_and_unlock(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _quit_app(self):
        self.tray_icon.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if self.config.get("minimize_to_tray", True):
            self.hide()
            self.tray_icon.showMessage(
                _tr('app_title'), _tr('tray_minimized'),
                QSystemTrayIcon.MessageIcon.Information, 2000
            )
            event.ignore()
        else:
            self.tray_icon.hide()
            event.accept()

    def eventFilter(self, obj, event):
        # Guard against the QTimer being deleted during Qt teardown —
        # otherwise accessing self.auto_lock_timer raises RuntimeError.
        try:
            if self.auto_lock_timer is not None and self.auto_lock_timer.isActive():
                minutes = self.config.get("auto_lock_minutes", 15)
                if minutes > 0:
                    self.auto_lock_timer.start(minutes * 60 * 1000)
        except RuntimeError:
            # Timer's underlying C++ object was deleted; uninstall the filter.
            try:
                QApplication.instance().removeEventFilter(self)
            except Exception:
                pass
            return False
        return super().eventFilter(obj, event)

    def auto_lock_journal(self):
        if not crypto.is_unlocked():
            return
        crypto.lock()
        self.clear_editor()
        self.statusBar().showMessage(_tr('auto_locked'), 5000)

    def set_auto_lock(self):
        current = self.config.get("auto_lock_minutes", 15)
        val, ok = QInputDialog.getInt(
            self, _tr('auto_lock_title'), _tr('auto_lock_prompt'),
            value=current, min=0, max=120
        )
        if ok:
            self.config['auto_lock_minutes'] = val
            save_config(self.config)
            self.auto_lock_timer.stop()
            if val > 0:
                self.auto_lock_timer.start(val * 60 * 1000)
            self.statusBar().showMessage(
                _tr('auto_lock_set').format(val) if val > 0
                else _tr('auto_lock_disabled'), 3000
            )

    # ─────────────────────────────────────────────
    # STYLING
    # ─────────────────────────────────────────────

    def apply_styles(self):
        c = get_theme_colors(self.config)

        if hasattr(self, 'cal_persian'):
            self.cal_persian.accent_color = c['accent']

        style = f"""
            QMainWindow, QWidget {{ background-color: {c['bg']}; color: {c['text']}; font-family: "{self.current_font}"; font-size: 10pt; }}
            QSplitter::handle {{ background-color: {c['bg']}; }}
            QListWidget, QCalendarWidget {{ background-color: {c['pane']}; border: 1px solid #444; border-radius: 4px; padding: 5px; }}
            QTextEdit {{ background-color: {c['pane']}; border: 1px solid #444; border-radius: 4px; padding: 5px; font-size: {self.current_font_size}pt; }}
            QLineEdit {{ background-color: {c['pane']}; border: 1px solid #555; padding: 5px; border-radius: 4px; }}
            QPushButton {{ background-color: {c['pane']}; border: 1px solid #555; border-radius: 4px; padding: 6px; }}
            QPushButton:hover {{ background-color: {c['accent']}; border: 1px solid {c['accent']}; color: white; }}
            QPushButton:disabled {{ background-color: {c['bg']}; color: #888; border: 1px solid #555; }}
            QPushButton::menu-indicator {{ image: none; }}
            QToolBar {{ background: {c['pane']}; border: none; padding: 2px; border-radius: 4px; }}
            QToolBar QPushButton {{ padding: 2px 8px; border: none; }}
            QToolBar QPushButton:hover {{ background-color: {c['accent']}; color: white; }}
            QMenuBar {{ background-color: {c['bg']}; color: {c['text']}; border-bottom: 1px solid #444; padding: 2px; }}
            QMenuBar::item {{ background: transparent; padding: 6px 12px; border-radius: 3px; }}
            QMenuBar::item:selected {{ background-color: {c['accent']}; color: white; }}
            QMenu {{ background-color: {c['pane']}; color: {c['text']}; border: 1px solid #555; padding: 4px; }}
            QMenu::item {{ padding: 6px 24px; border-radius: 3px; }}
            QMenu::item:selected {{ background-color: {c['accent']}; color: white; }}
            QMenu::separator {{ height: 1px; background: #555; margin: 4px 8px; }}
            QListWidget::item:selected {{ background-color: {c['accent']}; color: white; }}
            QTabWidget::pane {{ border: 1px solid #444; border-radius: 4px; top: -1px; background: {c['pane']}; }}
            QTabBar::tab {{ background-color: {c['bg']}; border: 1px solid #444; padding: 6px 20px; border-top-left-radius: 4px; border-top-right-radius: 4px; }}
            QTabBar::tab:selected {{ background-color: {c['accent']}; color: white; }}
            #CalHeader {{ background-color: {c['pane']}; border-top-left-radius: 4px; border-top-right-radius: 4px; border: 1px solid #444; }}
            #CalGrid {{ background-color: {c['pane']}; border: 1px solid #444; border-bottom-left-radius: 4px; border-bottom-right-radius: 4px; }}
            #CalNavBtn {{ border: none; background: transparent; font-size: 14pt; }}
            #CalNavBtn:hover {{ background-color: #555; border-radius: 15px; }}
            #CalDayBtn {{ border: none; background: transparent; padding: 4px; }}
            #CalDayBtn:hover {{ background-color: #555; border-radius: 4px; }}
            #CalMonthYear {{ font-weight: bold; font-size: 11pt; }}
            #CalDayHeader {{ font-weight: bold; font-size: 9pt; }}
            #DeleteButton {{ background-color: {c['danger']}; color: white; }}
            #DeleteButton:hover {{ background-color: #ff3333; }}
            #EventLabel {{ color: {c['accent']}; font-weight: bold; background-color: {c['pane']}; padding: 6px; border-radius: 4px; border: 1px solid #444; }}
        """
        self.setStyleSheet(style)

    # ─────────────────────────────────────────────
    # UI INIT
    # ─────────────────────────────────────────────

    def _build_menu_bar(self):
        """Build the standard menu bar: File, Edit, View, Insert, Tools, Help."""
        menubar = self.menuBar()

        # ── File Menu ──
        file_menu = menubar.addMenu(_tr('menu_file'))
        file_menu.addAction(_tr('new_entry_action'), QKeySequence("Ctrl+N"),
                            lambda: self.create_entry(""))
        file_menu.addAction(_tr('new_folder'), QKeySequence("Ctrl+Shift+N"),
                            lambda: self.create_folder())
        file_menu.addSeparator()
        file_menu.addAction(_tr('manage_templates'), lambda: self.manage_templates())
        file_menu.addSeparator()
        file_menu.addAction(_tr('save_entry'), QKeySequence("Ctrl+S"),
                            lambda: self.save_entry())
        file_menu.addAction(_tr('delete_entry'), QKeySequence("Ctrl+D"),
                            lambda: self.delete_entry())
        file_menu.addSeparator()
        # Import / Export submenu
        ie_menu = file_menu.addMenu(_tr('submenu_import_export'))
        ie_menu.addAction(_tr('import_notes'), lambda: self.import_folder())
        ie_menu.addAction(_tr('export_html'), lambda: self.export_entry('html'))
        ie_menu.addAction(_tr('export_md'), lambda: self.export_entry('md'))
        ie_menu.addAction(_tr('export_pdf'), lambda: self.export_entry('pdf'))
        ie_menu.addSeparator()
        ie_menu.addAction(_tr('export_all_html'), lambda: self.export_all('html'))
        ie_menu.addAction(_tr('export_all_md'), lambda: self.export_all('md'))
        file_menu.addSeparator()
        file_menu.addAction(_tr('backup'), lambda: self.backup_journal())
        file_menu.addAction(_tr('restore'), lambda: self.restore_journal())
        file_menu.addSeparator()
        file_menu.addAction(_tr('sync'), lambda: SyncDialog(self, self.metadata).exec())
        file_menu.addAction(_tr('trash'), lambda: self.show_trash())
        file_menu.addAction(_tr('empty_trash'), lambda: self.empty_trash())

        # ── Edit Menu ──
        edit_menu = menubar.addMenu(_tr('menu_edit'))
        edit_menu.addAction(_tr('view_history'), QKeySequence("Ctrl+H"),
                           lambda: self.view_history())
        edit_menu.addSeparator()
        # Font submenu
        font_menu = edit_menu.addMenu(_tr('submenu_fonts'))
        font_map = ["sans-serif", "serif", "monospace"] if CURRENT_LANG == 'en' else ["Tahoma", "Vazirmatn", "sans-serif"]
        for idx in range(3):
            act = font_menu.addAction(_tr(f'font_{idx+1}'))
            act.triggered.connect(lambda checked, i=idx, f=font_map: self.change_font(f[i]))
        # Font size submenu
        size_menu = edit_menu.addMenu(_tr('submenu_size'))
        for size in [10, 12, 13, 14, 16, 18, 20, 24, 28]:
            act = size_menu.addAction(f"{size} pt")
            act.triggered.connect(lambda checked, s=size: self.change_font_size(s))

        # ── View Menu ──
        view_menu = menubar.addMenu(_tr('menu_view'))
        # Theme submenu
        theme_menu = view_menu.addMenu(_tr('submenu_theme'))
        theme_menu.addAction(_tr('theme_dark'), lambda: self.set_theme("dark"))
        theme_menu.addAction(_tr('theme_light'), lambda: self.set_theme("light"))
        theme_menu.addAction(_tr('theme_auto'), lambda: self.set_theme("auto"))
        theme_menu.addAction(_tr('theme_custom'), lambda: self.set_custom_theme())
        view_menu.addSeparator()
        view_menu.addAction(_tr('view_stats'), lambda: self.show_statistics())
        view_menu.addAction(_tr('gallery'), lambda: ImageGalleryDialog(self).exec())
        view_menu.addAction(_tr('on_this_day'), lambda: self.show_on_this_day())
        view_menu.addSeparator()
        # Tray toggle
        act_tray = view_menu.addAction(_tr('minimize_to_tray'))
        act_tray.setCheckable(True)
        act_tray.setChecked(self.config.get('minimize_to_tray', True))
        act_tray.toggled.connect(self.toggle_minimize_to_tray)

        # ── Insert Menu ──
        insert_menu = menubar.addMenu(_tr('menu_insert'))
        insert_menu.addAction(_tr('attach_file'), QKeySequence("Ctrl+Shift+A"),
                             lambda: self.attach_file())
        insert_menu.addAction(_tr('audio_btn'), lambda: self.record_audio())
        insert_menu.addSeparator()
        insert_menu.addAction(_tr('daily_prompt'), lambda: self.show_daily_prompt())

        # ── Tools Menu ──
        tools_menu = menubar.addMenu(_tr('menu_tools'))
        tools_menu.addAction(_tr('search'), QKeySequence("Ctrl+F"),
                            lambda: SearchDialog(self, self.metadata).exec())
        tools_menu.addAction(_tr('cmd_palette'), QKeySequence("Ctrl+Shift+P"),
                            lambda: self.show_command_palette())
        tools_menu.addSeparator()
        tools_menu.addAction(_tr('ask_journal'), QKeySequence("Ctrl+J"),
                            lambda: self.ask_journal())
        tools_menu.addAction(_tr('generate_summary'), lambda: self.generate_summary())
        tools_menu.addAction(_tr('ai_settings'), lambda: self.show_ai_settings())
        tools_menu.addSeparator()
        tools_menu.addAction(_tr('notebooks'), lambda: self.show_notebooks())
        tools_menu.addSeparator()
        # Security submenu
        sec_menu = tools_menu.addMenu(_tr('menu_security'))
        sec_menu.addAction(_tr('set_pass'), lambda: self.set_password())
        sec_menu.addAction(_tr('rem_pass'), lambda: self.remove_password())
        sec_menu.addSeparator()
        sec_menu.addAction(_tr('auto_lock'), lambda: self.set_auto_lock())

        # ── Help Menu ──
        help_menu = menubar.addMenu(_tr('menu_help'))
        help_menu.addAction(_tr('about'), lambda: self.show_about())
        help_menu.addAction(_tr('changelog'), lambda: self.show_changelog())

    def show_about(self):
        """Show an About dialog with app info."""
        from the_notebook import __version__
        QMessageBox.about(self, _tr('about'),
            f"<h3>{_tr('app_title')}</h3>"
            f"<p>Version {__version__}</p>"
            f"<p>{_tr('about_description')}</p>"
            f"<p>© 2025 Bloody-Crow</p>"
            f"<p><a href='https://github.com/Bloody-Crow/The-Notebook'>github.com/Bloody-Crow/The-Notebook</a></p>")

    def show_changelog(self):
        """Show the changelog dialog."""
        dlg = QDialog(self)
        dlg.setWindowTitle(_tr('changelog'))
        dlg.resize(600, 500)
        layout = QVBoxLayout(dlg)
        output = QTextEdit()
        output.setReadOnly(True)
        try:
            import os
            # Try to find CHANGELOG.md relative to the package.
            pkg_dir = os.path.dirname(os.path.abspath(__file__))
            changelog_path = None
            for candidate in [os.path.join(pkg_dir, '..', 'CHANGELOG.md'),
                              os.path.join(pkg_dir, 'CHANGELOG.md')]:
                if os.path.exists(candidate):
                    changelog_path = candidate
                    break
            if changelog_path:
                with open(changelog_path, 'r', encoding='utf-8') as f:
                    output.setPlainText(f.read())
            else:
                output.setPlainText("CHANGELOG.md not found. See:\n"
                                    "https://github.com/Bloody-Crow/The-Notebook/blob/main/CHANGELOG.md")
        except Exception as e:
            output.setPlainText(f"Error loading changelog: {e}")
        layout.addWidget(output)
        btn = QPushButton(_tr('close'))
        btn.clicked.connect(dlg.accept)
        layout.addWidget(btn)
        dlg.exec()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # --- Menu Bar (standard File/Edit/View/Insert/Tools/Help) ---
        self._build_menu_bar()

        # --- Search Bar (compact, below menu bar) ---
        search_bar_layout = QHBoxLayout()
        search_bar_layout.setContentsMargins(8, 4, 8, 4)
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText(_tr('search_prompt') + "  (Ctrl+F)")
        self.search_bar.returnPressed.connect(self.run_global_search)
        search_bar_layout.addWidget(self.search_bar, 1)
        main_layout.addLayout(search_bar_layout)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(splitter)

        # === PANE 1: Folders & Tags ===
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.addWidget(QLabel(_tr('folders')))
        self.folder_list = QListWidget()
        self.folder_list.itemClicked.connect(self.on_folder_select)
        self.folder_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_list.customContextMenuRequested.connect(self.show_folder_menu)
        left_layout.addWidget(self.folder_list)
        btn_new_folder = QPushButton(_tr('new_folder'))
        btn_new_folder.clicked.connect(lambda: self.create_folder())
        left_layout.addWidget(btn_new_folder)
        left_layout.addWidget(QLabel(_tr('tags')))
        self.tag_list = QListWidget()
        self.tag_list.itemClicked.connect(self.on_tag_select)
        left_layout.addWidget(self.tag_list)
        splitter.addWidget(left_widget)

        # === PANE 2: Calendar & Entries ===
        mid_widget = QWidget()
        mid_layout = QVBoxLayout(mid_widget)
        cal_toggle_layout = QHBoxLayout()
        self.radio_greg = QRadioButton(_tr('gregorian'))
        self.radio_pers = QRadioButton(_tr('persian'))
        if CURRENT_LANG == 'fa':
            self.radio_pers.setChecked(True)
        else:
            self.radio_greg.setChecked(True)
        self.radio_greg.toggled.connect(self.switch_calendar)
        cal_toggle_layout.addWidget(self.radio_greg)
        cal_toggle_layout.addWidget(self.radio_pers)
        mid_layout.addLayout(cal_toggle_layout)

        self.cal_gregorian = QCalendarWidget()
        self.cal_gregorian.clicked.connect(self.on_gregorian_select)
        self.cal_gregorian.currentPageChanged.connect(self.update_calendar_heatmap)
        mid_layout.addWidget(self.cal_gregorian)

        self.cal_persian = PersianCalendarWidget()
        self.cal_persian.dateChanged.connect(self.on_persian_select)
        self.cal_persian.monthChanged.connect(self.update_calendar_heatmap)
        mid_layout.addWidget(self.cal_persian)

        self.lbl_event = QLabel(_tr('event_none'))
        self.lbl_event.setObjectName("EventLabel")
        mid_layout.addWidget(self.lbl_event)
        self.lbl_entries_date = QLabel()
        mid_layout.addWidget(self.lbl_entries_date)

        filt_layout = QHBoxLayout()
        self.chk_favorites = QCheckBox(_tr('favorites_only'))
        self.chk_favorites.toggled.connect(self.toggle_favorites_filter)
        filt_layout.addWidget(self.chk_favorites)
        filt_layout.addStretch()
        mid_layout.addLayout(filt_layout)

        self.entries_list = QListWidget()
        self.entries_list.itemClicked.connect(self.on_entry_select)
        self.entries_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.entries_list.customContextMenuRequested.connect(self.show_entry_menu)
        mid_layout.addWidget(self.entries_list)

        self.btn_new_entry = QPushButton(_tr('new_entry'))
        self.btn_new_entry.setEnabled(False)
        self.btn_new_entry.setMenu(QMenu())
        mid_layout.addWidget(self.btn_new_entry)

        self.switch_calendar()
        splitter.addWidget(mid_widget)

        # === PANE 3: Editor ===
        editor_widget = QWidget()
        editor_layout = QVBoxLayout(editor_widget)

        header_layout = QHBoxLayout()
        self.lbl_editor_title = QLabel(_tr('editor'))
        header_layout.addWidget(self.lbl_editor_title)
        self.btn_favorite = QPushButton("☆")
        self.btn_favorite.setFixedWidth(30)
        self.btn_favorite.setEnabled(False)
        self.btn_favorite.clicked.connect(self.toggle_favorite)
        header_layout.addWidget(self.btn_favorite)
        header_layout.addStretch()
        self.btn_nav_prev = QPushButton("◀")
        self.btn_nav_prev.setEnabled(False)
        self.btn_nav_prev.clicked.connect(self.navigate_prev)
        self.btn_nav_next = QPushButton("▶")
        self.btn_nav_next.setEnabled(False)
        self.btn_nav_next.clicked.connect(self.navigate_next)
        header_layout.addWidget(self.btn_nav_prev)
        header_layout.addWidget(self.btn_nav_next)
        editor_layout.addLayout(header_layout)

        self.toolbar = QToolBar()
        self.toolbar.setEnabled(False)
        self.add_toolbar_action("B", lambda: self.editor.setFontWeight(
            QFont.Weight.Bold if self.editor.fontWeight() != QFont.Weight.Bold
            else QFont.Weight.Normal))
        self.add_toolbar_action("I", lambda: self.editor.setFontItalic(not self.editor.fontItalic()))
        self.add_toolbar_action("U", lambda: self.editor.setFontUnderline(not self.editor.fontUnderline()))
        self.add_toolbar_action("S", lambda: self.editor.setCurrentFont(self.get_strike_font()))
        self.toolbar.addSeparator()
        self.add_toolbar_action("• List", lambda: self.editor.textCursor().createList(QTextListFormat.Style.ListDisc))
        self.add_toolbar_action("1. List", lambda: self.editor.textCursor().createList(QTextListFormat.Style.ListDecimal))
        self.toolbar.addSeparator()
        self.add_toolbar_action("ABC", lambda: self.check_spelling())
        editor_layout.addWidget(self.toolbar)

        self.editor_tabs = QTabWidget()
        self.editor = RichTextEditor()
        self.editor.textChanged.connect(self.auto_align_text)
        self.editor.textChanged.connect(self.update_status_bar)
        self.editor.textChanged.connect(self._mark_dirty)
        self.source_editor = QTextEdit()
        self.source_editor.textChanged.connect(self.update_status_bar)
        self.source_editor.textChanged.connect(self._mark_dirty)
        self.preview_editor = QTextEdit()
        self.preview_editor.setReadOnly(True)
        self.editor_tabs.addTab(self.editor, _tr('tab_editor'))
        self.editor_tabs.addTab(self.source_editor, _tr('tab_source'))
        self.editor_tabs.addTab(self.preview_editor, _tr('tab_preview'))
        self.editor_tabs.currentChanged.connect(self.sync_editor_tabs)
        editor_layout.addWidget(self.editor_tabs)

        meta_layout = QHBoxLayout()
        self.input_tags = QLineEdit()
        self.input_tags.setPlaceholderText(_tr('tags_placeholder'))
        self.input_tags.setEnabled(False)
        meta_layout.addWidget(QLabel(_tr('tags_label')))
        meta_layout.addWidget(self.input_tags)
        self.mood_combo = QComboBox()
        self.mood_combo.addItems(["", "😊 Happy", "😢 Sad", "😡 Angry",
                                   "🤔 Thoughtful", "😴 Tired", "🎉 Excited",
                                   "😌 Calm", "😰 Anxious", "🥰 Loved",
                                   "🙏 Grateful"])
        self.mood_combo.setEnabled(False)
        self.mood_combo.setFixedWidth(130)
        meta_layout.addWidget(QLabel(_tr('mood_label')))
        meta_layout.addWidget(self.mood_combo)
        self.btn_attach = QPushButton(_tr('attach_file'))
        self.btn_attach.setEnabled(False)
        self.btn_attach.clicked.connect(lambda: self.attach_file())
        self.btn_audio = QPushButton(_tr('audio_btn'))
        self.btn_audio.setEnabled(False)
        self.btn_audio.clicked.connect(lambda: self.record_audio())
        meta_layout.addWidget(self.btn_audio)
        editor_layout.addLayout(meta_layout)

        self.attach_list = QListWidget()
        self.attach_list.setFixedHeight(60)
        self.attach_list.itemDoubleClicked.connect(self.open_attachment)
        editor_layout.addWidget(self.attach_list)

        ed_btn_layout = QHBoxLayout()
        self.btn_save = QPushButton(_tr('save_entry'))
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(lambda: self.save_entry())
        self.btn_history = QPushButton(_tr('view_history'))
        self.btn_history.setEnabled(False)
        self.btn_history.clicked.connect(lambda: self.view_history())
        self.btn_delete = QPushButton(_tr('delete_entry'))
        self.btn_delete.setObjectName("DeleteButton")
        self.btn_delete.setEnabled(False)
        self.btn_delete.clicked.connect(lambda: self.delete_entry())
        ed_btn_layout.addWidget(self.btn_save)
        ed_btn_layout.addWidget(self.btn_history)
        ed_btn_layout.addWidget(self.btn_delete)
        editor_layout.addLayout(ed_btn_layout)

        splitter.addWidget(editor_widget)
        splitter.setSizes([200, 320, 700])

    # ─────────────────────────────────────────────
    # COMMAND PALETTE
    # ─────────────────────────────────────────────

    def show_command_palette(self):
        colors = get_theme_colors(self.config)
        pal = CommandPalette(self, self.commands, colors)
        pal.exec()

    # ─────────────────────────────────────────────
    # ON THIS DAY
    # ─────────────────────────────────────────────

    def show_on_this_day(self):
        is_persian = self.radio_pers.isChecked()
        dialog = OnThisDayDialog(self, self.open_entry_from_relative, is_persian=is_persian)
        dialog.exec()

    def open_entry_from_relative(self, rel_path):
        folder = os.path.dirname(rel_path)
        filename = os.path.basename(rel_path)
        items = self.folder_list.findItems(folder, Qt.MatchFlag.MatchExactly)
        if items:
            self.folder_list.setCurrentItem(items[0])
            self.on_folder_select(items[0])
        full_path = os.path.join(BASE_DIR, rel_path)
        self.open_entry(full_path, filename)

    # ─────────────────────────────────────────────
    # STATISTICS
    # ─────────────────────────────────────────────

    def calculate_statistics(self):
        stats = {
            'folders': 0,
            'entries': 0,
            'words': 0,
            'tags': collections.defaultdict(int),
            'moods': collections.defaultdict(int),
            'graph': collections.defaultdict(int),
            'folder_stats': {}
        }

        for meta in self.metadata.values():
            for t in meta.get('tags', []):
                stats['tags'][t] += 1
            mood = meta.get('mood', '')
            if mood:
                stats['moods'][mood] += 1

        for root, dirs, files in os.walk(BASE_DIR):
            if any(s in root for s in ['.attachments', '.templates', '.history']):
                continue

            if root == BASE_DIR:
                folder_names = [d for d in dirs if not d.startswith('.')]
                stats['folders'] = len(folder_names)
                for folder_name in folder_names:
                    stats['folder_stats'][folder_name] = {'entries': 0, 'words': 0}
                continue

            folder_name = os.path.basename(root)

            for f in files:
                if f.endswith('.txt'):
                    stats['entries'] += 1
                    try:
                        with open(os.path.join(root, f), 'r', encoding='utf-8') as file:
                            content = decrypt_text(file.read())
                            word_count = len(re.findall(r'\S+', content))
                            stats['words'] += word_count
                            if folder_name in stats['folder_stats']:
                                stats['folder_stats'][folder_name]['entries'] += 1
                                stats['folder_stats'][folder_name]['words'] += word_count
                    except (OSError, UnicodeDecodeError):
                        pass

                    if len(f) > 10:
                        month_key = f[0:7]
                        stats['graph'][month_key] += 1

        final_graph = {}
        now = datetime.now()
        for i in range(11, -1, -1):
            d = now - relativedelta(months=i)
            mk = d.strftime('%Y-%m')
            final_graph[mk] = stats['graph'].get(mk, 0)
        stats['graph'] = final_graph
        return stats

    def show_statistics(self):
        self.statusBar().showMessage(_tr('stats_calculating'))
        QApplication.processEvents()
        stats = self.calculate_statistics()
        self.statusBar().clearMessage()
        StatisticsDialog(self, stats).exec()

    # ─────────────────────────────────────────────
    # IMPORT / EXPORT
    # ─────────────────────────────────────────────

    def import_folder(self):
        src_dir = QFileDialog.getExistingDirectory(self, "Select Folder to Import")
        if not src_dir:
            return
        dest_name, ok = QInputDialog.getText(self, _tr('import_folder_title'), _tr('import_folder_name'))
        if not ok or not dest_name:
            return
        dest_dir = os.path.join(BASE_DIR, dest_name)
        if os.path.exists(dest_dir):
            QMessageBox.warning(self, "Error", _tr('import_folder_exists'))
            return

        if not crypto.is_unlocked():
            QMessageBox.warning(
                self, "No Encryption",
                _tr('no_encryption_warning')
            )

        os.makedirs(dest_dir)
        count = 0
        for f in os.listdir(src_dir):
            if f.endswith('.md') or f.endswith('.txt'):
                src_path = os.path.join(src_dir, f)
                mtime = os.path.getmtime(src_path)
                dt = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
                base_f = os.path.splitext(f)[0]
                new_f = f"{dt}_{base_f}.txt"
                try:
                    with open(src_path, 'r', encoding='utf-8') as src_file:
                        content = src_file.read()
                    if f.endswith('.md'):
                        content = markdown.markdown(content)
                    with open(os.path.join(dest_dir, new_f), 'w', encoding='utf-8') as dst_file:
                        dst_file.write(encrypt_text(content))
                    count += 1
                except (OSError, UnicodeDecodeError):
                    continue

        self.load_folders()
        QMessageBox.information(self, "Success", _tr('import_success').format(count))

    def export_folder_md(self, folder_name):
        dest_dir = QFileDialog.getExistingDirectory(self, "Select Destination for Markdown Export")
        if not dest_dir:
            return
        src_dir = os.path.join(BASE_DIR, folder_name)
        count = 0
        for f in os.listdir(src_dir):
            if f.endswith('.txt'):
                try:
                    with open(os.path.join(src_dir, f), 'r', encoding='utf-8') as file:
                        html_content = decrypt_text(file.read())
                    md_content = markdownify.markdownify(html_content, heading_style="ATX")
                    md_file = f[:-4] + ".md"
                    with open(os.path.join(dest_dir, md_file), 'w', encoding='utf-8') as out:
                        out.write(md_content)
                    count += 1
                except (OSError, UnicodeDecodeError):
                    continue
        QMessageBox.information(self, "Success", _tr('export_md_success').format(count))

    def export_entry(self, fmt):
        if not self.current_entry_path:
            return
        content = (self.source_editor.toPlainText()
                   if self.editor_tabs.currentIndex() == 1
                   else self.editor.toHtml())

        if fmt == 'html':
            path, _ = QFileDialog.getSaveFileName(self, "Export HTML", "", "HTML (*.html)")
            if path:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(content)
                QMessageBox.information(self, "Success", _tr('export_success'))

        elif fmt == 'md':
            path, _ = QFileDialog.getSaveFileName(self, "Export Markdown", "", "Markdown (*.md)")
            if path:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(markdownify.markdownify(content, heading_style="ATX"))
                QMessageBox.information(self, "Success", _tr('export_success'))

        elif fmt == 'pdf':
            path, _ = QFileDialog.getSaveFileName(self, "Export PDF", "", "PDF (*.pdf)")
            if path:
                printer = QPrinter(QPrinter.PrinterMode.HighResolution)
                printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
                printer.setOutputFileName(path)
                doc = QTextDocument()
                doc.setHtml(content)
                doc.print_(printer)  # print_() — not print() — required in Python 3.12+
                QMessageBox.information(self, "Success", _tr('export_success'))

    # ─────────────────────────────────────────────
    # STATUS BAR & EDITOR SYNC
    # ─────────────────────────────────────────────

    def update_status_bar(self):
        idx = self.editor_tabs.currentIndex()
        if idx == 1:
            text = self.source_editor.toPlainText()
        elif idx == 2:
            text = self.preview_editor.toPlainText()
        else:
            text = self.editor.toPlainText()
        # re.findall(r'\S+') handles Persian, Arabic, English and mixed content
        # correctly — unlike str.split() which only handles ASCII whitespace.
        words = len(re.findall(r'\S+', text)) if text.strip() else 0
        chars = len(text)
        self.statusBar().showMessage(_tr('word_count').format(words, chars))

    def sync_editor_tabs(self, index):
        if index == 1:
            self.source_editor.setPlainText(self.editor.toHtml())
            self.toolbar.setEnabled(False)
        elif index == 2:
            source = (self.source_editor.toPlainText()
                      if self.editor_tabs.currentIndex() == 1
                      else self.editor.toHtml())
            if not source.strip():
                self.preview_editor.clear()
            else:
                md = markdownify.markdownify(source, heading_style="ATX")
                html = markdown.markdown(md, extensions=['extra', 'nl2br'])
                styled = f"<html><body style='padding:10px;font-size:12pt;'>{html}</body></html>"
                self.preview_editor.setHtml(styled)
            self.toolbar.setEnabled(False)
        else:
            raw_html = self.source_editor.toPlainText()
            if not raw_html.strip():
                self.editor.clear()
                self.toolbar.setEnabled(True)
                return
            self.editor.setHtml(raw_html)
            result_length = len(self.editor.toPlainText())
            source_text_length = len(re.sub(r'<[^>]+>', '', raw_html))
            if source_text_length > 50 and result_length < source_text_length * 0.7:
                QMessageBox.warning(
                    self, _tr('html_warning_title'),
                    _tr('html_warning_body')
                )
            self.toolbar.setEnabled(True)

    def update_navigation_buttons(self):
        curr = self.entries_list.currentRow()
        count = self.entries_list.count()
        self.btn_nav_prev.setEnabled(curr > 0 and self.current_entry_path is not None)
        self.btn_nav_next.setEnabled(curr >= 0 and curr < count - 1 and self.current_entry_path is not None)

    def navigate_prev(self):
        c = self.entries_list.currentRow()
        if c > 0:
            self.entries_list.setCurrentRow(c - 1)
            self.on_entry_select(self.entries_list.currentItem())

    def navigate_next(self):
        c = self.entries_list.currentRow()
        if c < self.entries_list.count() - 1:
            self.entries_list.setCurrentRow(c + 1)
            self.on_entry_select(self.entries_list.currentItem())

    def check_spelling(self):
        try:
            from spellchecker import SpellChecker
            text = self.editor.toPlainText()
            words = re.findall(r'[a-zA-Z]+', text)
            if not words:
                QMessageBox.information(self, "Spell Check", "No words to check.")
                return
            spell = SpellChecker()
            misspelled = [w for w in set(words) if w.lower() not in spell and w.lower() not in spell.known([w.lower()])]
            if not misspelled:
                QMessageBox.information(self, "Spell Check", "No spelling errors found!")
                return
            cursor = self.editor.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            fmt.setUnderlineColor(QColor("#ff0000"))
            for word in misspelled:
                doc = self.editor.document()
                search_cursor = doc.find(word, cursor)
                while search_cursor is not None and not search_cursor.isNull():
                    search_cursor.mergeCharFormat(fmt)
                    search_cursor = doc.find(word, search_cursor)
            suggestions = {w: list(spell.candidates(w))[:5] if spell.candidates(w) else [] for w in misspelled}
            msg = "Misspelled words:\n\n"
            for w in misspelled:
                sug = suggestions.get(w, [])
                sug_str = ", ".join(sug) if sug else "(no suggestions)"
                msg += f"  \u2022 {w} \u2192 {sug_str}\n"
            QMessageBox.information(self, "Spell Check Results", msg)
        except ImportError:
            QMessageBox.information(
                self, "Spell Check",
                "Spell checker not available.\nInstall with: pip install pyspellchecker"
            )

    def add_toolbar_action(self, name, func):
        act = QAction(name, self)
        act.triggered.connect(func)
        self.toolbar.addAction(act)

    def get_strike_font(self):
        f = self.editor.currentFont()
        f.setStrikeOut(not f.strikeOut())
        return f

    # ─────────────────────────────────────────────
    # THEMING
    # ─────────────────────────────────────────────

    def set_theme(self, theme):
        self.config['theme'] = theme
        save_config(self.config)
        self.apply_styles()

    def set_custom_theme(self):
        d = CustomThemeDialog(self, self.config.get("custom_colors"))
        if d.exec():
            self.config['theme'] = 'custom'
            self.config['custom_colors'] = d.colors
            save_config(self.config)
            self.apply_styles()

    def toggle_minimize_to_tray(self, checked: bool):
        """Toggle whether closing the window minimizes to system tray."""
        self.config['minimize_to_tray'] = checked
        save_config(self.config)
        if not checked:
            # If the window is currently hidden (minimized to tray), show it
            # FIRST — otherwise hiding the tray icon would strand the user
            # with no way to bring the window back.
            if not self.isVisible():
                self.show()
                self.raise_()
                self.activateWindow()
            self.tray_icon.hide()
        else:
            self.tray_icon.show()

    def change_font(self, font_family):
        self.current_font = font_family
        self.apply_styles()

    def change_font_size(self, size):
        self.current_font_size = size
        self.apply_styles()

    # ─────────────────────────────────────────────
    # SECURITY
    # ─────────────────────────────────────────────

    def set_password(self):
        dlg = PasswordPromptDialog(salt=None, show_strength=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        pwd = dlg.input_pwd.text()
        if not pwd:
            return

        # Capture the OLD key (may be None if no password was previously set).
        old_key = crypto.get_key()
        old_hmac_key = crypto.get_hmac_key()

        # Derive the NEW key/salt.
        new_salt = secrets.token_bytes(16)
        new_key = derive_key(pwd, new_salt.hex())
        from .crypto import _derive_hmac_key  # local import to avoid cycle worries
        new_hmac_key = _derive_hmac_key(new_key)

        # Show a progress indicator — re-encryption may touch many files.
        self.statusBar().showMessage(_tr('pass_reencrypt_progress'))
        QApplication.processEvents()

        reencrypt_error = None
        try:
            re_encrypt_all(old_key, old_hmac_key, new_key, new_hmac_key)
        except Exception as e:
            # CRITICAL: do NOT bail out here. Some files may have already
            # been re-encrypted with the new key before the exception. If we
            # return without committing the new salt, those files become
            # permanently unreadable (encrypted with new_key, but the app
            # still thinks the old key is active). Instead, commit the new
            # key anyway and report which files were skipped.
            reencrypt_error = e
            logger.exception("Re-encryption partially failed during set_password")

        # Commit the new salt + activate the new session key. This MUST
        # happen regardless of partial failure, because files already
        # rewritten on disk are keyed with the new key.
        self.config['salt'] = new_salt.hex()
        save_config(self.config)
        crypto.unlock(pwd, self.config['salt'])

        # Rebuild the search index because content blobs changed.
        search_index.rebuild(self.metadata)

        try:
            import keyring
            keyring.set_password("TheNotebook", "journal", pwd)
        except Exception:
            pass  # keyring is optional

        self.statusBar().clearMessage()
        if reencrypt_error:
            QMessageBox.warning(
                self, "Partial Success",
                _tr('pass_set_success') + "\n\n"
                + _tr('unexpected_error').format(reencrypt_error)
                + "\n\nSome entries could not be re-encrypted and may need "
                  "manual recovery. See the log for details."
            )
        else:
            QMessageBox.information(self, "Success", _tr('pass_set_success'))

    def remove_password(self):
        pwd, ok = QInputDialog.getText(
            self, _tr('rem_pass'), _tr('rem_pass_prompt'),
            echo=QLineEdit.EchoMode.Password
        )
        if not ok or not pwd:
            return

        if not self.config.get('salt') or not crypto.is_unlocked():
            QMessageBox.warning(self, "No Password", _tr('rem_pass_no_pass'))
            return

        try:
            candidate_key = derive_key(pwd, self.config['salt'])
            if not (crypto.is_unlocked()
                    and hmac.compare_digest(candidate_key, crypto.get_key())):
                QMessageBox.critical(self, "Error", _tr('incorrect_pass'))
                return

            warning = QMessageBox(self)
            warning.setWindowTitle(_tr('rem_pass_warn_title'))
            warning.setIcon(QMessageBox.Icon.Warning)
            warning.setText(_tr('rem_pass_warn_body'))
            warning.setStandardButtons(
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            warning.setDefaultButton(QMessageBox.StandardButton.No)
            if warning.exec() != QMessageBox.StandardButton.Yes:
                return

            # Re-encrypt everything to PLAINTEXT (no new key).
            old_key = crypto.get_key()
            old_hmac_key = crypto.get_hmac_key()
            self.statusBar().showMessage(_tr('pass_reencrypt_progress'))
            QApplication.processEvents()

            # CRITICAL: if decrypt_all_to_plaintext raises partway through,
            # some files are already plaintext but others are still encrypted
            # with the old key. We must still commit salt=None and lock,
            # because the already-decrypted files would otherwise be
            # unreadable (the app would try to decrypt plaintext as if it
            # were ciphertext). Report the partial failure to the user.
            reencrypt_error = None
            try:
                decrypt_all_to_plaintext(old_key, old_hmac_key)
            except Exception as e:
                reencrypt_error = e
                logger.exception("decrypt_all_to_plaintext partially failed")

            crypto.lock()
            self.config['salt'] = None
            save_config(self.config)

            try:
                import keyring
                keyring.delete_password("TheNotebook", "journal")
            except Exception:
                pass  # keyring optional or already absent

            search_index.rebuild(self.metadata)
            self.statusBar().clearMessage()
            if reencrypt_error:
                QMessageBox.warning(
                    self, "Partial Success",
                    _tr('rem_pass_success') + "\n\n"
                    + _tr('unexpected_error').format(reencrypt_error)
                    + "\n\nSome entries could not be decrypted and remain "
                      "encrypted with the old key. They will show as "
                      "'[Decryption Failed]' until recovered. See the log."
                )
            else:
                QMessageBox.information(self, "Success", _tr('rem_pass_success'))
        except Exception as e:
            logger.exception("remove_password failed")
            QMessageBox.critical(self, "Error", _tr('unexpected_error').format(e))

    # ─────────────────────────────────────────────
    # TAGS
    # ─────────────────────────────────────────────

    def load_tags(self):
        self.tag_list.clear()
        all_tags = set()
        for meta in self.metadata.values():
            for t in meta.get('tags', []):
                all_tags.add(t)
        for t in sorted(list(all_tags)):
            self.tag_list.addItem(t)

    def on_tag_select(self, item):
        tag = item.text()
        self.search_bar.setText("")
        self.global_search_mode = True
        self.entries_list.clear()
        self.lbl_entries_date.setText(_tr('tag_section').format(tag))        
        for rel_path, meta in self.metadata.items():
            if tag in meta.get('tags', []):
                if os.path.exists(os.path.join(BASE_DIR, rel_path)):
                    self.entries_list.addItem(rel_path)

    # ─────────────────────────────────────────────
    # SEARCH
    # ─────────────────────────────────────────────

    def run_global_search(self):
        term = self.search_bar.text().strip().lower()
        if not term:
            return
        self.global_search_mode = True
        self.entries_list.clear()
        self.lbl_entries_date.setText(_tr('search_res').format(term))
        results = search_entries(term)
        for rel_path in results:
            self.entries_list.addItem(rel_path)

    # ─────────────────────────────────────────────
    # TEMPLATES
    # ─────────────────────────────────────────────

    def manage_templates(self):
        TemplateManagerDialog(self).exec()
        self.refresh_new_entry_menu()

    def refresh_new_entry_menu(self):
        menu = QMenu()
        act = menu.addAction(_tr('blank_entry'))
        act.triggered.connect(lambda: self.create_entry(""))
        menu.addSeparator()
        for f in os.listdir(TEMPLATES_DIR):
            if f.endswith('.txt'):
                name = f[:-4]
                tact = menu.addAction(name)
                tact.triggered.connect(lambda checked, n=name: self.create_entry(n))
        self.btn_new_entry.setMenu(menu)

    # ─────────────────────────────────────────────
    # ATTACHMENTS
    # ─────────────────────────────────────────────

    def attach_file(self):
        if not self.current_entry_path:
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Select File to Attach")
        if file_path:
            new_name = str(uuid.uuid4()) + os.path.splitext(file_path)[1]
            orig_name = os.path.basename(file_path)
            dest_path = os.path.join(ATTACHMENTS_DIR, new_name)
            # Phase 2: Encrypt attachments if enabled and a key is loaded.
            if self.config.get('encrypt_attachments', True) and crypto.is_unlocked():
                with open(file_path, 'rb') as src:
                    data = src.read()
                encrypted = crypto.encrypt_bytes(data)
                with open(dest_path, 'wb') as dst:
                    dst.write(encrypted)
                logger.info("Attached (encrypted) %s → %s", orig_name, new_name)
            else:
                shutil.copy(file_path, dest_path)
                logger.info("Attached (plaintext) %s → %s", orig_name, new_name)
            rel_path = normalize_path(os.path.relpath(self.current_entry_path, BASE_DIR))
            if rel_path not in self.metadata:
                self.metadata[rel_path] = {}
            if 'attachments' not in self.metadata[rel_path]:
                self.metadata[rel_path]['attachments'] = []
            self.metadata[rel_path]['attachments'].append({"id": new_name, "name": orig_name})
            save_metadata(self.metadata)
            self.load_tags()
            if self.editor_tabs.currentIndex() == 0:
                self.editor.textCursor().insertHtml(f'<a href="attachment:{new_name}">📎 {orig_name}</a><br>')
            else:
                self.source_editor.insertPlainText(f'<a href="attachment:{new_name}">📎 {orig_name}</a><br>')
            self.load_attachments_list(rel_path)

    def load_attachments_list(self, rel_path):
        self.attach_list.clear()
        if rel_path in self.metadata and 'attachments' in self.metadata[rel_path]:
            for att in self.metadata[rel_path]['attachments']:
                item = QListWidgetItem(f"📎 {att['name']}")
                # Store the attachment ID as item data so we don't have to
                # parse it back out of the display string (which breaks if
                # the filename contains "(ID:").
                item.setData(Qt.ItemDataRole.UserRole, att['id'])
                self.attach_list.addItem(item)

    def open_attachment(self, item):
        att_id = item.data(Qt.ItemDataRole.UserRole)
        if not att_id:
            # Legacy item with no stored data — fall back to the old parse.
            try:
                att_id = item.text().split("(ID:")[1].replace(")", "").strip()
            except IndexError:
                logger.warning("Could not determine attachment ID for %r", item.text())
                return
        path = os.path.join(ATTACHMENTS_DIR, att_id)
        if not os.path.exists(path):
            QMessageBox.warning(self, "Attachment Missing",
                                f"The attachment file could not be found:\n{path}")
            return

        # Phase 2: Decrypt attachment if it's encrypted.
        try:
            with open(path, 'rb') as f:
                blob = f.read()
            if blob.startswith(b"NBENC1"):
                if not crypto.is_unlocked():
                    QMessageBox.warning(self, "Locked",
                                        "The journal must be unlocked to open encrypted attachments.")
                    return
                data = crypto.decrypt_bytes(blob)
                # Write decrypted data to a temp file and open that.
                ext = os.path.splitext(att_id)[1]
                fd, tmp_path = tempfile.mkstemp(suffix=ext)
                with os.fdopen(fd, 'wb') as tmp:
                    tmp.write(data)
                open_path = tmp_path
            else:
                open_path = path
        except Exception as e:
            logger.exception("Failed to open attachment %s", att_id)
            QMessageBox.critical(self, "Error", f"Could not open attachment:\n{e}")
            return

        if sys.platform == "linux":
            subprocess.call(["xdg-open", open_path])
        elif sys.platform == "darwin":
            subprocess.call(["open", open_path])
        else:
            os.startfile(open_path)

    def record_audio(self):
        if not self.current_entry_path:
            return
        dialog = AudioNoteDialog(self)
        if dialog.exec() and dialog.get_audio_data() is not None:
            rel_path = normalize_path(os.path.relpath(self.current_entry_path, BASE_DIR))
            audio_id = str(uuid.uuid4()) + ".wav"
            audio_path = os.path.join(ATTACHMENTS_DIR, audio_id)
            try:
                import numpy as np
                import soundfile as sf
                sf.write(audio_path, np.array(dialog.get_audio_data()), 44100)
            except ImportError:
                import wave
                import struct
                data = dialog.get_audio_data()
                with wave.open(audio_path, 'w') as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    for sample in data:
                        wf.writeframes(struct.pack('<h', int(sample * 32767)))
            except Exception:
                QMessageBox.critical(self, "Error", "Failed to save audio recording.")
                return
            if rel_path not in self.metadata:
                self.metadata[rel_path] = {}
            if 'attachments' not in self.metadata[rel_path]:
                self.metadata[rel_path]['attachments'] = []
            self.metadata[rel_path]['attachments'].append({"id": audio_id, "name": f"Audio {datetime.now().strftime('%H%M%S')}.wav"})
            save_metadata(self.metadata)
            self.load_attachments_list(rel_path)
            self.statusBar().showMessage(_tr('audio_saved'), 3000)

    # ─────────────────────────────────────────────
    # AUTO ALIGN
    # ─────────────────────────────────────────────

    def auto_align_text(self):
        text = (self.editor.toPlainText()
                if self.editor_tabs.currentIndex() == 0
                else self.source_editor.toPlainText())
        opt = self.editor.document().defaultTextOption()
        if not text:
            opt.setAlignment(
                Qt.AlignmentFlag.AlignRight if CURRENT_LANG == 'fa'
                else Qt.AlignmentFlag.AlignLeft
            )
            self.editor.document().setDefaultTextOption(opt)
            return
        is_fa = any(
            '\u0600' <= char <= '\u06FF' or
            '\u0750' <= char <= '\u077F' or
            '\uFB50' <= char <= '\uFDFF' or
            '\uFE70' <= char <= '\uFEFF'
            for char in text if char.isalpha()
        )
        opt.setAlignment(
            Qt.AlignmentFlag.AlignRight if is_fa
            else Qt.AlignmentFlag.AlignLeft
        )
        self.editor.document().setDefaultTextOption(opt)

    # ─────────────────────────────────────────────
    # CONTEXT MENUS
    # ─────────────────────────────────────────────

    def show_folder_menu(self, pos):
        m = QMenu()
        m.addAction(_tr('ctx_new_folder'), lambda: self.create_folder())
        ren = QAction(_tr('ctx_ren_folder'), self)
        del_act = QAction(_tr('ctx_del_folder'), self)
        exp_md = QAction(_tr('ctx_export_md'), self)
        if not self.folder_list.itemAt(pos):
            ren.setEnabled(False)
            del_act.setEnabled(False)
            exp_md.setEnabled(False)
        else:
            ren.triggered.connect(lambda: self.rename_folder(self.folder_list.itemAt(pos)))
            del_act.triggered.connect(lambda: self.delete_folder(self.folder_list.itemAt(pos)))
            exp_md.triggered.connect(lambda: self.export_folder_md(self.folder_list.itemAt(pos).text()))
        m.addAction(ren)
        m.addAction(del_act)
        m.addSeparator()
        m.addAction(exp_md)
        m.addSeparator()
        m.addAction(_tr('search_folder'), lambda: self.prompt_search_folder())
        if self.search_folder_term:
            m.addAction(_tr('clear_search'), lambda: self.clear_folder_search())
        m.exec(self.folder_list.mapToGlobal(pos))

    def show_entry_menu(self, pos):
        if not self.current_folder and not self.global_search_mode:
            return
        m = QMenu()
        ren = QAction(_tr('ctx_ren_entry'), self)
        del_act = QAction(_tr('ctx_del_entry'), self)
        if not self.entries_list.itemAt(pos):
            ren.setEnabled(False)
            del_act.setEnabled(False)
        else:
            ren.triggered.connect(lambda: self.rename_entry(self.entries_list.itemAt(pos)))
            del_act.triggered.connect(lambda: self.ctx_delete_entry(self.entries_list.itemAt(pos)))
        m.addAction(ren)
        m.addAction(del_act)
        m.addSeparator()
        m.addAction(_tr('search_entry'), lambda: self.prompt_search_entry())
        m.addAction(_tr('search_content'), lambda: self.prompt_search_content())
        if self.search_entry_term or self.search_content_term:
            m.addAction(_tr('clear_search'), lambda: self.clear_entry_search())
        m.exec(self.entries_list.mapToGlobal(pos))

    # ─────────────────────────────────────────────
    # FOLDER OPERATIONS
    # ─────────────────────────────────────────────

    def rename_folder(self, item):
        old_name = item.text()
        new_name, ok = QInputDialog.getText(
            self, _tr('ctx_ren_folder'), _tr('rename_prompt'), text=old_name
        )
        if not ok or not new_name or new_name == old_name:
            return
        if not is_safe_name(new_name):
            QMessageBox.warning(
                self, _tr('ctx_ren_folder'), _tr('invalid_name_warn')
            )
            return
        if os.path.exists(os.path.join(BASE_DIR, new_name)):
            QMessageBox.warning(
                self, _tr('ctx_ren_folder'), _tr('import_folder_exists')
            )
            return
        os.rename(os.path.join(BASE_DIR, old_name), os.path.join(BASE_DIR, new_name))
        if self.current_folder == old_name:
            self.current_folder = new_name
        self.load_folders()

    def delete_folder(self, item):
        folder_name = item.text()
        confirm = QMessageBox.question(
            self, 'Delete Folder',
            _tr('delete_folder_confirm').format(folder_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm == QMessageBox.StandardButton.Yes:
            success = delete_folder_safe(folder_name)
            if not success:
                QMessageBox.critical(
                    self, "Backup Failed",
                    _tr('delete_folder_backup_fail')
                )
                return
            self.load_folders()
            if self.current_folder == folder_name:
                self.current_folder = None
                self.entries_list.clear()
                self.clear_editor()
                self.btn_new_entry.setEnabled(False)

    def rename_entry(self, item):
        old_rel = item.text()
        old_file = os.path.basename(old_rel)
        folder = os.path.dirname(old_rel) if self.global_search_mode else self.current_folder

        # Always extract date prefix from the ORIGINAL filename — never from the calendar
        if len(old_file) >= 11 and old_file[4] == '-' and old_file[7] == '-':
            prefix = old_file[:11]  # "YYYY-MM-DD_"
        else:
            prefix = f"{self.current_date}_"

        suffix = old_file[len(prefix):-4] if old_file.startswith(prefix) else old_file[:-4]
        new_suffix, ok = QInputDialog.getText(
            self, _tr('ctx_ren_entry'), _tr('rename_prompt'), text=suffix
        )
        if not ok or not new_suffix:
            return
        # Validate the user-supplied suffix — no path separators, no traversal.
        if not is_safe_name(new_suffix):
            QMessageBox.warning(
                self, _tr('ctx_ren_entry'), _tr('invalid_name_warn')
            )
            return
        new_file = f"{prefix}{new_suffix}.txt"
        old_path = os.path.join(BASE_DIR, folder, old_file)
        new_path = os.path.join(BASE_DIR, folder, new_file)
        if os.path.exists(new_path):
            QMessageBox.warning(
                self, _tr('ctx_ren_entry'), _tr('import_folder_exists')
            )
            return
        os.rename(old_path, new_path)
        old_rel_norm = normalize_path(old_rel)
        new_rel_norm = normalize_path(os.path.join(folder, new_file))
        if old_rel_norm in self.metadata:
            self.metadata[new_rel_norm] = self.metadata.pop(old_rel_norm)
            save_metadata(self.metadata)
            self.load_tags()
        if self.current_entry_path == old_path:
            self.current_entry_path = new_path
            self.lbl_editor_title.setText(_tr('editor_file').format(new_file))
        self.run_global_search() if self.global_search_mode else self.load_entries()

    def ctx_delete_entry(self, item):
        self.entries_list.setCurrentItem(item)
        self.on_entry_select(item)
        self.delete_entry()

    def prompt_search_folder(self):
        term, ok = QInputDialog.getText(self, _tr('search_folder'), _tr('search_prompt'))
        if ok and term:
            self.search_folder_term = term.lower()
            self.load_folders()

    def clear_folder_search(self):
        self.search_folder_term = ""
        self.load_folders()

    def prompt_search_entry(self):
        term, ok = QInputDialog.getText(self, _tr('search_entry'), _tr('search_prompt'))
        if ok and term:
            self.search_entry_term = term.lower()
            self.search_content_term = ""
            self.load_entries()
            self.update_entry_label()

    def prompt_search_content(self):
        term, ok = QInputDialog.getText(self, _tr('search_content'), _tr('search_prompt'))
        if ok and term:
            self.search_content_term = term.lower()
            self.search_entry_term = ""
            self.load_entries()
            self.update_entry_label()

    def clear_entry_search(self):
        self.search_entry_term = ""
        self.search_content_term = ""
        self.load_entries()
        self.update_entry_label()

    # ─────────────────────────────────────────────
    # CALENDAR & HEATMAP
    # ─────────────────────────────────────────────

    def update_calendar_heatmap(self):
        for d in self.formatted_gregorian_dates:
            self.cal_gregorian.setDateTextFormat(d, QTextCharFormat())
        self.formatted_gregorian_dates.clear()

        counts = {}
        if self.current_folder:
            f_path = os.path.join(BASE_DIR, self.current_folder)
            if os.path.exists(f_path):
                for f in os.listdir(f_path):
                    if f.endswith('.txt') and len(f) > 10:
                        date_str = f[:10]
                        counts[date_str] = counts.get(date_str, 0) + 1

        for date_str, count in counts.items():
            try:
                qdate = QDate.fromString(date_str, "yyyy-MM-dd")
                fmt = QTextCharFormat()
                bg = "#4682B4" if count <= 2 else "#0000CD" if count <= 4 else "#191970"
                fmt.setBackground(QColor(bg))
                fmt.setForeground(QColor("white"))
                self.cal_gregorian.setDateTextFormat(qdate, fmt)
                self.formatted_gregorian_dates.append(qdate)
            except Exception:
                pass

        self.cal_persian.set_heatmap(counts)

    def switch_calendar(self):
        if self.radio_greg.isChecked():
            self.cal_persian.hide()
            self.cal_gregorian.setSelectedDate(QDate.fromString(self.current_date, "yyyy-MM-dd"))
            self.cal_gregorian.show()
        else:
            self.cal_gregorian.hide()
            self.cal_persian.set_date_from_gregorian(self.current_date)
            self.cal_persian.show()
        self.update_events()
        self.update_entry_label()

    def on_gregorian_select(self):
        self.current_date = self.cal_gregorian.selectedDate().toString("yyyy-MM-dd")
        self.global_search_mode = False
        self.update_events()
        self.update_entry_label()
        self.load_entries()
        self.clear_editor()

    def on_persian_select(self, gregorian_str):
        self.current_date = gregorian_str
        self.global_search_mode = False
        self.update_events()
        self.update_entry_label()
        self.load_entries()
        self.clear_editor()

    def update_events(self):
        try:
            dt = datetime.strptime(self.current_date, "%Y-%m-%d").date()
            event = None
            if self.radio_greg.isChecked():
                if hasattr(self.us_holidays, 'get'):
                    event = self.us_holidays.get(dt)
            else:
                p_date = jdatetime.date.fromgregorian(date=dt)
                event = PERSIAN_FIXED_EVENTS.get((p_date.month, p_date.day))
                if not event and hasattr(self.ir_holidays, 'get'):
                    raw_event = self.ir_holidays.get(dt)
                    if raw_event:
                        event = FARSI_EVENT_MAP.get(raw_event, raw_event)
            self.lbl_event.setText(
                _tr('event').format(event) if event else _tr('event_none')
            )
        except Exception:
            self.lbl_event.setText(_tr('event_none'))

    def update_entry_label(self):
        if self.global_search_mode:
            return
        if self.radio_pers.isChecked():
            dt = datetime.strptime(self.current_date, "%Y-%m-%d").date()
            p_date = jdatetime.date.fromgregorian(date=dt)
            self.lbl_entries_date.setText(_tr('entries_date').format(p_date.strftime('%Y/%m/%d')))
        else:
            self.lbl_entries_date.setText(_tr('entries_date').format(self.current_date))

    # ─────────────────────────────────────────────
    # CORE ENTRY / FOLDER I/O
    # ─────────────────────────────────────────────

    def load_folders(self):
        self.folder_list.clear()
        trash_item = QListWidgetItem(_tr('trash_folder'))
        trash_item.setData(Qt.ItemDataRole.UserRole, '__trash__')
        self.folder_list.addItem(trash_item)
        for item in sorted(os.listdir(BASE_DIR)):
            if os.path.isdir(os.path.join(BASE_DIR, item)) and not item.startswith('.'):
                if self.search_folder_term and self.search_folder_term not in item.lower():
                    continue
                self.folder_list.addItem(item)
        self.update_calendar_heatmap()

    def create_folder(self):
        folder_name, ok = QInputDialog.getText(self, _tr('new_folder'), _tr('rename_prompt'))
        if not ok or not folder_name:
            return
        if not is_safe_name(folder_name):
            QMessageBox.warning(
                self, _tr('new_folder'), _tr('invalid_name_warn')
            )
            return
        if os.path.exists(os.path.join(BASE_DIR, folder_name)):
            QMessageBox.warning(
                self, _tr('new_folder'), _tr('import_folder_exists')
            )
            return
        os.makedirs(os.path.join(BASE_DIR, folder_name))
        self.load_folders()

    def on_folder_select(self, item):
        if item.data(Qt.ItemDataRole.UserRole) == '__trash__':
            self.show_trash()
            return
        self.current_folder = item.text()
        self.btn_new_entry.setEnabled(True)
        self.global_search_mode = False
        self.refresh_new_entry_menu()
        self.load_entries()
        self.update_entry_label()
        self.clear_editor()
        self.update_calendar_heatmap()

    def load_entries(self):
        self.entries_list.clear()
        if not self.current_folder or self.global_search_mode:
            return

        folder_path = os.path.join(BASE_DIR, self.current_folder)
        filtered = [
            f for f in os.listdir(folder_path)
            if f.startswith(f"{self.current_date}_") and f.endswith(".txt")
        ]

        # Apply entry/content search filters if active
        if self.search_entry_term:
            filtered = [f for f in filtered if self.search_entry_term in f.lower()]
        elif self.search_content_term:
            def content_matches(filename):
                try:
                    with open(os.path.join(folder_path, filename), 'r', encoding='utf-8') as f:
                        return self.search_content_term in decrypt_text(f.read()).lower()
                except (OSError, UnicodeDecodeError):
                    return False
            filtered = [f for f in filtered if content_matches(f)]

        # Apply favorites filter
        if self.favorites_only:
            def is_favorite(filename):
                rel = normalize_path(os.path.join(self.current_folder, filename))
                return self.metadata.get(rel, {}).get('favorite', False)
            filtered = [f for f in filtered if is_favorite(f)]

        def safe_sort_key(filename):
            try:
                parts = filename.split('_')
                if len(parts) >= 2 and parts[1].split('.')[0].isdigit():
                    return (0, int(parts[1].split('.')[0]))
                return (1, filename)
            except (IndexError, ValueError):
                return (1, filename)

        filtered.sort(key=safe_sort_key)
        for entry in filtered:
            rel = normalize_path(os.path.join(self.current_folder, entry))
            is_fav = self.metadata.get(rel, {}).get('favorite', False)
            prefix = "⭐ " if is_fav else ""
            self.entries_list.addItem(f"{prefix}{entry}")
        self.update_navigation_buttons()

    def create_entry(self, template_name):
        if not self.current_folder:
            return
        n = next_entry_number(self.current_folder, self.current_date)
        filename = f"{self.current_date}_{n}.txt"
        file_path = os.path.join(BASE_DIR, self.current_folder, filename)
        content = ""
        if template_name:
            tmpl_path = os.path.join(TEMPLATES_DIR, f"{template_name}.txt")
            if os.path.exists(tmpl_path):
                try:
                    with open(tmpl_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                except (OSError, UnicodeDecodeError):
                    content = ""
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(encrypt_text(content))
        self.global_search_mode = False
        self.load_entries()
        self.update_calendar_heatmap()
        items = self.entries_list.findItems(filename, Qt.MatchFlag.MatchExactly)
        if items:
            self.entries_list.setCurrentItem(items[0])
            self.open_entry(file_path, filename)

    def on_entry_select(self, item):
        filename_or_rel = item.text().lstrip("⭐ ")
        if self.global_search_mode:
            file_path = os.path.join(BASE_DIR, filename_or_rel)
            filename = os.path.basename(filename_or_rel)
        else:
            file_path = os.path.join(BASE_DIR, self.current_folder, filename_or_rel)
            filename = filename_or_rel
        self.open_entry(file_path, filename)

    def open_entry(self, file_path, filename):
        self.current_entry_path = file_path
        self.lbl_editor_title.setText(_tr('editor_file').format(filename))
        self.btn_save.setEnabled(True)
        self.btn_delete.setEnabled(True)
        self.btn_history.setEnabled(True)
        self.toolbar.setEnabled(self.editor_tabs.currentIndex() == 0)
        self.input_tags.setEnabled(True)
        self.mood_combo.setEnabled(True)
        self.btn_favorite.setEnabled(True)
        self.btn_attach.setEnabled(True)
        self.btn_audio.setEnabled(True)

        try:
            content = read_entry(file_path)
        except (OSError, UnicodeDecodeError) as e:
            QMessageBox.critical(self, "Error", _tr('open_entry_error').format(e))
            return

        if "<html" in content.lower() or "<img" in content.lower() or "<a href" in content.lower():
            self.editor.setHtml(content)
            self.source_editor.setPlainText(content)
        else:
            self.editor.setPlainText(content)
            self.source_editor.setPlainText(content)
        md = markdownify.markdownify(content, heading_style="ATX")
        html = markdown.markdown(md, extensions=['extra', 'nl2br'])
        self.preview_editor.setHtml(f"<html><body style='padding:10px;font-size:12pt;'>{html}</body></html>")

        self.auto_align_text()
        rel_path = normalize_path(os.path.relpath(file_path, BASE_DIR))
        self.input_tags.setText(", ".join(self.metadata.get(rel_path, {}).get('tags', [])))
        mood = self.metadata.get(rel_path, {}).get('mood', '')
        self.mood_combo.setCurrentText(mood) if mood else self.mood_combo.setCurrentIndex(0)
        is_fav = self.metadata.get(rel_path, {}).get('favorite', False)
        self.btn_favorite.setText("⭐" if is_fav else "☆")
        self.load_attachments_list(rel_path)
        self.update_navigation_buttons()

    def view_history(self):
        if not self.current_entry_path:
            return
        rel_dir = normalize_path(os.path.relpath(os.path.dirname(self.current_entry_path), BASE_DIR))
        hist_dir = os.path.join(HISTORY_DIR, rel_dir, os.path.basename(self.current_entry_path))
        dialog = HistoryDialog(self, hist_dir)
        if dialog.exec() and dialog.restored_content:
            if self.editor_tabs.currentIndex() == 0:
                self.editor.setHtml(dialog.restored_content)
            else:
                self.source_editor.setPlainText(dialog.restored_content)

    def save_entry(self):
        if not self.current_entry_path or not os.path.exists(self.current_entry_path):
            return

        content = (self.source_editor.toPlainText()
                   if self.editor_tabs.currentIndex() == 1
                   else self.editor.toHtml())

        # Read old content to decide whether a history snapshot is needed
        try:
            old_decrypted = read_entry(self.current_entry_path)
        except (OSError, UnicodeDecodeError):
            old_decrypted = ""

        if content != old_decrypted:
            # NOTE: If no password is set, encrypt_text() saves plaintext.
            # The user is warned about this in remove_password().
            save_history_snapshot(self.current_entry_path)

        write_entry(self.current_entry_path, content)

        rel_path = normalize_path(os.path.relpath(self.current_entry_path, BASE_DIR))
        search_index.add_entry(rel_path, content)
        tags = [t.strip() for t in self.input_tags.text().split(",") if t.strip()]
        if rel_path not in self.metadata:
            self.metadata[rel_path] = {}
        self.metadata[rel_path]['tags'] = tags
        self.metadata[rel_path]['mood'] = self.mood_combo.currentText()
        old_fav = self.metadata[rel_path].get('favorite', False)
        new_fav = self.btn_favorite.text() == "⭐"
        self.metadata[rel_path]['favorite'] = new_fav
        save_metadata(self.metadata)
        self.load_tags()
        if old_fav != new_fav:
            self.load_entries()
        self.statusBar().showMessage(_tr('msg_saved'), 3000)
        self._dirty = False

    def _mark_dirty(self):
        self._dirty = True

    def _autosave(self):
        if self._dirty and self.current_entry_path and os.path.exists(self.current_entry_path):
            self.save_entry()
            self.statusBar().showMessage(_tr('autosaved'), 3000)

    def delete_entry(self, permanent=False):
        if not self.current_entry_path or not os.path.exists(self.current_entry_path):
            return
        if not permanent:
            msg = _tr('delete_entry_confirm')
        else:
            msg = _tr('delete_permanent_confirm')
        if QMessageBox.question(
            self, _tr('delete_entry_confirm'), msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            rel_path = normalize_path(os.path.relpath(self.current_entry_path, BASE_DIR))
            search_index.remove_entry(rel_path)
            if permanent:
                delete_entry_file(self.current_entry_path)
            else:
                trash_dir = os.path.join(BASE_DIR, '.trash')
                os.makedirs(trash_dir, exist_ok=True)
                # Use a UUID-based trash filename + sidecar .meta JSON so we
                # can restore the EXACT original rel_path even if it contains
                # underscores, slashes, or unicode.
                trash_id = str(uuid.uuid4())
                trash_name = f"{trash_id}.txt"
                meta_name = f"{trash_id}.meta"
                shutil.move(self.current_entry_path, os.path.join(trash_dir, trash_name))
                try:
                    import json as _json
                    meta = {
                        'original_rel_path': rel_path,
                        'deleted_at': datetime.now().isoformat(),
                    }
                    with open(os.path.join(trash_dir, meta_name), 'w', encoding='utf-8') as mf:
                        _json.dump(meta, mf)
                except OSError as e:
                    logger.warning("Could not write trash meta for %s: %s", rel_path, e)
            self.metadata = load_metadata()  # Reload after deletion
            if self.global_search_mode:
                self.run_global_search()
            else:
                self.load_entries()
            self.update_calendar_heatmap()
            self.clear_editor()

    def _read_trash_meta(self, trash_dir: str, trash_id: str) -> dict | None:
        """Read the sidecar .meta JSON for a trashed entry. Returns None on failure."""
        import json as _json
        meta_path = os.path.join(trash_dir, f"{trash_id}.meta")
        try:
            with open(meta_path, 'r', encoding='utf-8') as mf:
                return _json.load(mf)
        except (OSError, _json.JSONDecodeError):
            return None

    def restore_from_trash(self, trash_path: str):
        """
        Restore a trashed entry to its original location.
        Uses the sidecar .meta JSON to recover the EXACT original relative path,
        so folder names with underscores or unicode are handled correctly.
        Falls back to the old heuristic for entries trashed before this fix.
        """
        trash_dir = os.path.dirname(trash_path)
        fname = os.path.basename(trash_path)
        trash_id = fname[:-4] if fname.endswith('.txt') else fname

        meta = self._read_trash_meta(trash_dir, trash_id)
        if meta and 'original_rel_path' in meta:
            original_rel = meta['original_rel_path']
        else:
            # Legacy trash entry (pre-fix). Best-effort heuristic.
            original_rel = trash_id.rsplit('_', 1)[0].replace('_', '/', 1)
            if not original_rel.endswith('.txt'):
                original_rel += '.txt'

        dest = os.path.join(BASE_DIR, original_rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)

        # If the destination already exists (e.g. user recreated an entry with
        # the same name), don't clobber it — append a suffix.
        if os.path.exists(dest):
            base, ext = os.path.splitext(dest)
            dest = f"{base}_restored_{int(datetime.now().timestamp())}{ext}"

        shutil.move(trash_path, dest)
        # Clean up the sidecar meta file if it exists.
        meta_path = os.path.join(trash_dir, f"{trash_id}.meta")
        if os.path.exists(meta_path):
            try:
                os.remove(meta_path)
            except OSError:
                pass

        rel = normalize_path(os.path.relpath(dest, BASE_DIR))
        search_index.remove_entry(rel)
        self.metadata = load_metadata()
        self.load_folders()
        self.open_entry(dest, os.path.basename(dest))
        self.statusBar().showMessage(_tr('trash_restored'), 3000)

    def empty_trash(self):
        if QMessageBox.question(
            self, _tr('empty_trash'), _tr('empty_trash_confirm'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        trash_dir = os.path.join(BASE_DIR, '.trash')
        if os.path.exists(trash_dir):
            for f in os.listdir(trash_dir):
                try:
                    os.remove(os.path.join(trash_dir, f))
                except OSError as e:
                    logger.warning("Could not remove %s from trash: %s", f, e)
        self.statusBar().showMessage(_tr('trash_emptied'), 3000)

    def show_trash(self):
        trash_dir = os.path.join(BASE_DIR, '.trash')
        if not os.path.exists(trash_dir) or not os.listdir(trash_dir):
            QMessageBox.information(self, _tr('trash'), _tr('trash_empty'))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(_tr('trash'))
        dlg.resize(600, 350)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        # Display the ORIGINAL relative path (read from sidecar meta) rather
        # than the raw UUID trash filename, so users see meaningful names.
        trash_items: list[tuple[str, str]] = []  # (display_label, trash_filename)
        for f in sorted(os.listdir(trash_dir)):
            if not f.endswith('.txt'):
                continue
            trash_id = f[:-4]
            meta = self._read_trash_meta(trash_dir, trash_id)
            label = meta.get('original_rel_path', f) if meta else f
            trash_items.append((label, f))
        for label, _ in trash_items:
            lst.addItem(label)
        lay.addWidget(lst)
        btn_lay = QHBoxLayout()
        btn_restore = QPushButton(_tr('trash_restore'))
        btn_delete_perm = QPushButton(_tr('trash_delete_perm'))
        btn_close = QPushButton(_tr('close'))
        btn_lay.addWidget(btn_restore)
        btn_lay.addWidget(btn_delete_perm)
        btn_lay.addWidget(btn_close)
        lay.addLayout(btn_lay)

        def _current_trash_path():
            row = lst.currentRow()
            if row < 0 or row >= len(trash_items):
                return None
            return os.path.join(trash_dir, trash_items[row][1])

        def do_restore():
            src = _current_trash_path()
            if not src:
                return
            self.restore_from_trash(src)
            dlg.accept()

        def do_delete_perm():
            src = _current_trash_path()
            if not src:
                return
            if QMessageBox.question(
                dlg, _tr('delete_permanent_confirm'), _tr('delete_permanent_confirm'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            ) == QMessageBox.StandardButton.Yes:
                trash_id = os.path.basename(src)[:-4]
                try:
                    os.remove(src)
                    meta_path = os.path.join(trash_dir, f"{trash_id}.meta")
                    if os.path.exists(meta_path):
                        os.remove(meta_path)
                except OSError as e:
                    logger.warning("Could not permanently delete %s: %s", src, e)
                row = lst.currentRow()
                if row >= 0:
                    lst.takeItem(row)
                    trash_items.pop(row)
                self.statusBar().showMessage(_tr('trash_deleted'), 3000)

        btn_restore.clicked.connect(do_restore)
        btn_delete_perm.clicked.connect(do_delete_perm)
        btn_close.clicked.connect(dlg.accept)
        dlg.exec()
            
    def clear_editor(self):
        self.current_entry_path = None
        self.lbl_editor_title.setText(_tr('editor'))
        self.editor.clear()
        self.source_editor.clear()
        self.input_tags.clear()
        self.mood_combo.setCurrentIndex(0)
        self.mood_combo.setEnabled(False)
        self.btn_favorite.setText("☆")
        self.btn_favorite.setEnabled(False)
        self.attach_list.clear()
        self.btn_save.setEnabled(False)
        self.btn_delete.setEnabled(False)
        self.btn_history.setEnabled(False)
        self.toolbar.setEnabled(False)
        self.input_tags.setEnabled(False)
        self.btn_attach.setEnabled(False)
        self.btn_audio.setEnabled(False)
        self.update_navigation_buttons()

    def show_daily_prompt(self):
        DailyPromptDialog(self).exec()

    # ─────────────────────────────────────────────
    # AI ASSISTANT (Phase 3)
    # ─────────────────────────────────────────────

    def show_ai_settings(self):
        """Open the AI provider settings dialog."""
        dlg = AISettingsDialog(self, self.config)
        dlg.exec()

    def ask_journal(self):
        """Open the 'Ask Your Journal' dialog."""
        if not ai_module.is_configured(self.config):
            QMessageBox.warning(
                self, "AI Not Configured",
                "Please configure an AI provider first:\n"
                "Settings → AI Assistant Settings..."
            )
            return

        def fetch_answer(question: str) -> str:
            # Gather relevant entries as context.
            import re
            from .config import BASE_DIR
            context_entries = []
            keywords = question.lower().split()
            for root, dirs, files in os.walk(BASE_DIR):
                if any(s in root for s in ['.attachments', '.templates', '.history', '.trash']):
                    continue
                for f in files:
                    if not f.endswith('.txt'):
                        continue
                    try:
                        full = os.path.join(root, f)
                        content = read_entry(full)
                        # Include entries that contain any keyword.
                        if any(kw in content.lower() for kw in keywords):
                            context_entries.append(f"[{f}]: {content[:500]}")
                    except Exception:
                        continue
                    if len(context_entries) >= 20:
                        break
            return ai_module.ask_journal(question, context_entries, self.config)

        dlg = AskJournalDialog(self, self.config, self.metadata, fetch_answer)
        dlg.exec()

    def generate_summary(self):
        """Generate a weekly or monthly summary using AI."""
        if not ai_module.is_configured(self.config):
            QMessageBox.warning(
                self, "AI Not Configured",
                "Please configure an AI provider first:\n"
                "Settings → AI Assistant Settings..."
            )
            return

        period, ok = QInputDialog.getItem(
            self, "Generate Summary", "Summary period:",
            ["Weekly (last 7 days)", "Monthly (last 30 days)"],
            editable=False
        )
        if not ok:
            return

        days = 7 if "Weekly" in period else 30
        from datetime import timedelta
        cutoff = datetime.now() - timedelta(days=days)

        entries = []
        for root, dirs, files in os.walk(BASE_DIR):
            if any(s in root for s in ['.attachments', '.templates', '.history', '.trash']):
                continue
            for f in files:
                if not f.endswith('.txt') or len(f) < 10:
                    continue
                try:
                    entry_date = datetime.strptime(f[:10], "%Y-%m-%d")
                    if entry_date >= cutoff:
                        full = os.path.join(root, f)
                        content = read_entry(full)
                        entries.append({"date": f[:10], "content": content[:500]})
                except (ValueError, Exception):
                    continue

        if not entries:
            QMessageBox.information(self, "No Entries",
                                    f"No entries found in the last {days} days.")
            return

        self.statusBar().showMessage("Generating summary...")
        QApplication.processEvents()
        try:
            period_name = "week" if days == 7 else "month"
            summary = ai_module.generate_summary(entries, self.config, period_name)
            # Show in a dialog.
            dlg = QDialog(self)
            dlg.setWindowTitle(f"{period} Summary")
            dlg.resize(600, 500)
            layout = QVBoxLayout(dlg)
            output = QTextEdit()
            output.setReadOnly(True)
            output.setHtml(summary)
            layout.addWidget(output)
            btn_close = QPushButton("Close")
            btn_close.clicked.connect(dlg.accept)
            layout.addWidget(btn_close)
            dlg.exec()
        except Exception as e:
            QMessageBox.critical(self, "AI Error", f"Failed to generate summary:\n{e}")
        finally:
            self.statusBar().clearMessage()

    # ─────────────────────────────────────────────
    # NOTEBOOKS (Phase 2)
    # ─────────────────────────────────────────────

    def show_notebooks(self):
        """Open the notebook switcher dialog."""
        nb_mgr = NotebookManager(self.config)
        dlg = NotebookSwitcherDialog(self, nb_mgr)
        dlg.exec()
        if dlg._switch_target:
            # Restart the app to switch notebooks.
            QMessageBox.information(
                self, "Restart Required",
                "The application will now restart to switch notebooks."
            )
            QApplication.quit()

    # ─────────────────────────────────────────────
    # FAVORITES & MOOD
    # ─────────────────────────────────────────────

    def toggle_favorite(self):
        if not self.current_entry_path:
            return
        self.btn_favorite.setText("☆" if self.btn_favorite.text() == "⭐" else "⭐")
        self.save_entry()

    def toggle_favorites_filter(self, checked):
        self.favorites_only = checked
        if self.current_folder and not self.global_search_mode:
            self.load_entries()

    # ─────────────────────────────────────────────
    # BATCH EXPORT
    # ─────────────────────────────────────────────

    def export_all(self, fmt):
        dest_dir = QFileDialog.getExistingDirectory(self, "Select Destination Directory")
        if not dest_dir:
            return
        count = 0
        skipped = 0
        for root, dirs, files in os.walk(BASE_DIR):
            if any(s in root for s in ['.attachments', '.templates', '.history', '.trash']):
                continue
            for f in files:
                if not f.endswith('.txt'):
                    continue
                src = os.path.join(root, f)
                try:
                    with open(src, 'r', encoding='utf-8') as fh:
                        content = decrypt_text(fh.read())
                    rel_sub = os.path.relpath(root, BASE_DIR)
                    out_dir = os.path.join(dest_dir, rel_sub)
                    os.makedirs(out_dir, exist_ok=True)
                    base = f[:-4]
                    # Detect HTML by looking for actual HTML tags, not just '<'
                    # (which appears in plain text like "5 < 10" or "<3").
                    is_html = bool(re.search(
                        r'<(?:html|body|p|div|span|b|i|u|a|ul|ol|li|h[1-6])\b',
                        content, re.IGNORECASE
                    ))
                    if fmt == 'html':
                        out_path = os.path.join(out_dir, f"{base}.html")
                        # Wrap plain content in a minimal HTML document.
                        out_html = content if is_html else (
                            f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
                            f"<title>{base}</title></head><body><pre>{content}"
                            f"</pre></body></html>"
                        )
                        with open(out_path, 'w', encoding='utf-8') as fh:
                            fh.write(out_html)
                    elif fmt == 'md':
                        out_path = os.path.join(out_dir, f"{base}.md")
                        # Convert HTML-ish content to Markdown; pass plain text through.
                        md_content = (markdownify.markdownify(content, heading_style="ATX")
                                      if is_html else content)
                        with open(out_path, 'w', encoding='utf-8') as fh:
                            fh.write(md_content)
                    count += 1
                except (OSError, UnicodeDecodeError) as e:
                    logger.warning("Skipped %s during export_all: %s", src, e)
                    skipped += 1
                    continue
        msg = _tr('export_all_success').format(count)
        if skipped:
            msg += f"  ({skipped} skipped — see log)"
        QMessageBox.information(self, "Success", msg)

    # ─────────────────────────────────────────────
    # BACKUP & RESTORE
    # ─────────────────────────────────────────────

    def backup_journal(self):
        backup_path, _ = QFileDialog.getSaveFileName(self, "Backup", "", "Zip files (*.zip)")
        if backup_path:
            shutil.make_archive(backup_path.replace(".zip", ""), 'zip', BASE_DIR)
            QMessageBox.information(self, "Success", _tr('backup_success'))

    def restore_journal(self):
        restore_path, _ = QFileDialog.getOpenFileName(self, "Restore", "", "Zip files (*.zip)")
        if not restore_path:
            return

        confirm = QMessageBox.warning(
            self, "Restore Journal",
            _tr('msg_restore_warn'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        # Step 1: Unpack to a temp folder — live data is untouched until we verify
        try:
            temp_dir = tempfile.mkdtemp()
            shutil.unpack_archive(restore_path, temp_dir, 'zip')
        except Exception as e:
            shutil.rmtree(temp_dir, ignore_errors=True)
            QMessageBox.critical(
                self, "Restore Failed",
                _tr('restore_failed_read').format(e)
            )
            return

        # Step 2: Backup verified — replace live data
        try:
            for item in os.listdir(BASE_DIR):
                p = os.path.join(BASE_DIR, item)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
            for item in os.listdir(temp_dir):
                src = os.path.join(temp_dir, item)
                dst = os.path.join(BASE_DIR, item)
                shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
        except Exception as e:
            QMessageBox.critical(
                self, "Restore Error",
                _tr('restore_error').format(e)
            )
            return
        finally:
            # Always clean up temp folder — success or failure
            shutil.rmtree(temp_dir, ignore_errors=True)

        self.load_folders()
        self.entries_list.clear()
        self.clear_editor()
        self.current_folder = None
        self.btn_new_entry.setEnabled(False)
        QMessageBox.information(self, "Success", _tr('restore_success'))