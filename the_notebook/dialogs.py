# dialogs.py — All QDialog subclasses.
# Depends on: i18n, crypto, config, models, widgets, PyQt6

import os
import collections
from datetime import datetime

import jdatetime
import markdown
import markdownify
import matplotlib
matplotlib.use('QtAgg')
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from PyQt6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton, QLineEdit,
    QTextEdit, QFormLayout, QGridLayout, QTabWidget,
    QWidget, QMessageBox, QInputDialog, QToolBar, QProgressBar,
    QTreeWidget, QTreeWidgetItem, QHeaderView,
    QComboBox, QCheckBox, QFileDialog, QColorDialog
)
from PyQt6.QtCore import Qt, QSize, QTimer
from PyQt6.QtGui import QPixmap, QIcon
from PyQt6.QtGui import QFont, QAction, QTextCursor

from .i18n import _tr, CURRENT_LANG, WRITING_PROMPTS_EN, WRITING_PROMPTS_FA
from .crypto import crypto, derive_key
from .config import BASE_DIR, TEMPLATES_DIR, HISTORY_DIR, ATTACHMENTS_DIR, normalize_path, load_metadata, save_metadata
from .models import read_entry, write_entry, search_entries
from .widgets import RichTextEditor


class CommandPalette(QDialog):
    def __init__(self, parent, commands, colors):
        super().__init__(parent)
        self.commands = commands
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Popup)
        self.resize(500, 300)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(_tr('cmd_placeholder'))
        self.search_input.textChanged.connect(self.filter_commands)
        self.search_input.returnPressed.connect(self.execute_command)
        self.search_input.setStyleSheet(
            f"padding: 10px; font-size: 14pt; border: none; "
            f"border-bottom: 1px solid {colors['text']}; "
            f"background-color: {colors['pane']}; color: {colors['text']};"
        )
        layout.addWidget(self.search_input)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            f"border: none; font-size: 12pt; "
            f"background-color: {colors['pane']}; color: {colors['text']};"
        )
        self.list_widget.itemDoubleClicked.connect(self.execute_command)
        layout.addWidget(self.list_widget)
        self.populate_list()

    def populate_list(self, filter_text=""):
        self.list_widget.clear()
        for cmd in self.commands:
            if filter_text.lower() in cmd['name'].lower():
                item = QListWidgetItem(cmd['name'])
                item.setData(Qt.ItemDataRole.UserRole, cmd['callback'])
                self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def filter_commands(self, text):
        self.populate_list(text)

    def execute_command(self):
        item = self.list_widget.currentItem()
        if item:
            callback = item.data(Qt.ItemDataRole.UserRole)
            self.accept()
            callback()


class LanguageDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Language / زبان")
        self.setFixedSize(300, 150)
        layout = QVBoxLayout(self)
        lbl = QLabel("Choose your application language:\nزبان برنامه را انتخاب کنید:")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("font-weight: bold;")
        layout.addWidget(lbl)
        btn_layout = QHBoxLayout()
        btn_en = QPushButton("English")
        btn_en.setMinimumHeight(40)
        btn_fa = QPushButton("فارسی")
        btn_fa.setMinimumHeight(40)
        btn_en.clicked.connect(lambda: self.select_language('en'))
        btn_fa.clicked.connect(lambda: self.select_language('fa'))
        btn_layout.addWidget(btn_en)
        btn_layout.addWidget(btn_fa)
        layout.addLayout(btn_layout)

    def select_language(self, lang):
        from .i18n import set_language
        set_language(lang)
        self.accept()


class PasswordPromptDialog(QDialog):
    MAX_ATTEMPTS = 5

    def __init__(self, salt, show_strength=False):
        super().__init__()
        self.salt = salt
        self.success = False
        self.attempts = 0
        self.show_strength = show_strength
        self._wait_timer = None  # QTimer used for non-blocking lockout wait
        self.setWindowTitle(
            _tr('set_pass_title') if show_strength else _tr('pass_prompt_title')
        )
        self.setFixedSize(380, 240 if show_strength else 180)

        layout = QVBoxLayout(self)
        self.lbl_status = QLabel(_tr('pass_prompt_label'))
        layout.addWidget(self.lbl_status)

        self.input_pwd = QLineEdit()
        self.input_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.input_pwd.returnPressed.connect(self.verify)
        layout.addWidget(self.input_pwd)

        if show_strength:
            self.strength_bar = QProgressBar()
            self.strength_bar.setRange(0, 100)
            self.strength_bar.setValue(0)
            self.strength_bar.setTextVisible(True)
            self.strength_bar.setFixedHeight(14)
            layout.addWidget(self.strength_bar)
            self.input_pwd.textChanged.connect(self._update_strength)

        self.lbl_attempts = QLabel("")
        self.lbl_attempts.setStyleSheet("color: #cc0000;")
        layout.addWidget(self.lbl_attempts)

        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton(_tr('pass_unlock_btn'))
        self.btn_ok.clicked.connect(self.verify)
        btn_cancel = QPushButton(_tr('pass_cancel_btn'))
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(btn_cancel)
        layout.addLayout(btn_layout)

        # Try keyring first
        if not show_strength:
            try:
                import keyring
                stored = keyring.get_password("TheNotebook", "journal")
                if stored:
                    self.input_pwd.setText(stored)
                    self.verify()
            except Exception:
                # keyring is optional — silently fall back to manual entry.
                pass

    def _update_strength(self):
        pwd = self.input_pwd.text()
        score = 0
        if len(pwd) >= 6:
            score += 20
        if len(pwd) >= 10:
            score += 20
        if any(c.isupper() for c in pwd):
            score += 15
        if any(c.islower() for c in pwd):
            score += 15
        if any(c.isdigit() for c in pwd):
            score += 15
        if any(c in "!@#$%^&*()_+-=[]{}|;:',.<>?/~`" for c in pwd):
            score += 15
        self.strength_bar.setValue(score)
        if score < 30:
            color = "#cc0000"
            label = _tr('strength_weak')
        elif score < 60:
            color = "#cc6600"
            label = _tr('strength_fair')
        elif score < 80:
            color = "#3399ff"
            label = _tr('strength_good')
        else:
            color = "#00cc00"
            label = _tr('strength_strong')
        self.strength_bar.setStyleSheet(
            f"QProgressBar::chunk {{ background-color: {color}; }}"
            f"QProgressBar {{ text-align: center; }}"
        )
        self.strength_bar.setFormat(label)

    def verify(self):
        pwd = self.input_pwd.text()
        if not pwd:
            return

        # If a wait is required (previous failed attempt), enforce it via a
        # non-blocking QTimer instead of time.sleep() — otherwise the whole
        # UI freezes.
        if self.attempts > 0:
            wait_seconds = 2 ** (self.attempts - 1)
            self.btn_ok.setEnabled(False)
            self.input_pwd.setEnabled(False)
            self.lbl_status.setText(_tr('pass_wait').format(wait_seconds))
            # Hold the pending password so we can finish verification when the
            # timer fires. We do NOT unlock yet.
            self._pending_pwd = pwd
            # Stop any previous wait timer before starting a new one.
            if self._wait_timer is not None:
                try:
                    self._wait_timer.stop()
                except RuntimeError:
                    pass
            self._wait_timer = QTimer(self)
            self._wait_timer.setSingleShot(True)
            self._wait_timer.timeout.connect(self._finish_verify_after_wait)
            self._wait_timer.start(wait_seconds * 1000)
            return

        self._do_unlock(pwd)

    def reject(self):
        # Stop the lockout wait timer if it's running, otherwise it fires
        # after the dialog is deleted and crashes.
        if getattr(self, '_wait_timer', None) is not None:
            try:
                self._wait_timer.stop()
            except RuntimeError:
                pass
            self._wait_timer = None
        super().reject()

    def closeEvent(self, event):
        # Same cleanup as reject() for the X-button / Esc paths.
        if getattr(self, '_wait_timer', None) is not None:
            try:
                self._wait_timer.stop()
            except RuntimeError:
                pass
            self._wait_timer = None
        super().closeEvent(event)

    def _finish_verify_after_wait(self):
        """Called when the lockout wait timer fires — now actually verify."""
        self.btn_ok.setEnabled(True)
        self.input_pwd.setEnabled(True)
        pwd = getattr(self, '_pending_pwd', '')
        self._pending_pwd = ''
        self._wait_timer = None
        self._do_unlock(pwd)

    def _do_unlock(self, pwd: str):
        """Attempt to unlock with the given password; handle failure."""
        if crypto.unlock(pwd, self.salt):
            self.success = True
            self.accept()
        else:
            self.attempts += 1
            remaining = self.MAX_ATTEMPTS - self.attempts
            if remaining <= 0:
                QMessageBox.critical(
                    self, _tr('pass_locked_out'),
                    _tr('pass_locked_out')
                )
                self.reject()
                return
            self.input_pwd.clear()
            self.lbl_status.setText(_tr('pass_try_again'))
            self.lbl_attempts.setText(
                _tr('pass_attempts_left').format(remaining)
            )


class CustomThemeDialog(QDialog):
    def __init__(self, parent, current_colors):
        super().__init__(parent)
        self.setWindowTitle(_tr('custom_theme_title'))
        self.colors = current_colors.copy() if current_colors else {
            "bg": "#1e1e1e", "pane": "#2d2d2d", "text": "#f0f0f0",
            "accent": "#000080", "danger": "#8b0000"
        }
        layout = QFormLayout(self)
        self.btns = {}
        from PyQt6.QtWidgets import QColorDialog
        for key, name in [
            ("bg", "Main Background"), ("pane", "Pane Background"),
            ("text", "Text Color"), ("accent", "Accent Color"),
            ("danger", "Delete Button")
        ]:
            btn = QPushButton(self.colors[key])
            btn.setStyleSheet(
                f"background-color: {self.colors[key]}; "
                f"color: {'#000' if key == 'text' else '#fff'};"
            )
            btn.clicked.connect(lambda checked, k=key: self.pick_color(k))
            self.btns[key] = btn
            layout.addRow(name, btn)
        save_btn = QPushButton(_tr('custom_theme_save'))
        save_btn.clicked.connect(self.accept)
        layout.addRow(save_btn)

    def pick_color(self, key):
        from PyQt6.QtWidgets import QColorDialog
        color = QColorDialog.getColor()
        if color.isValid():
            hex_col = color.name()
            self.colors[key] = hex_col
            self.btns[key].setText(hex_col)
            self.btns[key].setStyleSheet(
                f"background-color: {hex_col}; "
                f"color: {'#000' if key == 'text' else '#fff'};"
            )


class TemplateManagerDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(_tr('manage_templates'))
        self.resize(500, 400)
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        self.load_templates()
        layout.addWidget(self.list)
        btn_layout = QHBoxLayout()
        btn_new = QPushButton("New Template")
        btn_new.clicked.connect(self.new_template)
        btn_edit = QPushButton("Edit Template")
        btn_edit.clicked.connect(self.edit_template)
        btn_del = QPushButton("Delete")
        btn_del.clicked.connect(self.del_template)
        btn_layout.addWidget(btn_new)
        btn_layout.addWidget(btn_edit)
        btn_layout.addWidget(btn_del)
        layout.addLayout(btn_layout)

    def load_templates(self):
        self.list.clear()
        for f in os.listdir(TEMPLATES_DIR):
            if f.endswith('.txt'):
                self.list.addItem(f[:-4])

    def new_template(self):
        name, ok = QInputDialog.getText(self, _tr('template_new_title'), _tr('template_new_prompt'))
        if ok and name:
            with open(os.path.join(TEMPLATES_DIR, f"{name}.txt"), 'w') as f:
                f.write("New Template")
            self.load_templates()

    def edit_template(self):
        item = self.list.currentItem()
        if not item:
            return
        path = os.path.join(TEMPLATES_DIR, f"{item.text()}.txt")
        try:
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
        except (OSError, UnicodeDecodeError) as e:
            QMessageBox.critical(self, "Error", _tr('template_open_error').format(e))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(_tr('template_edit_title').format(item.text()))
        dialog.resize(700, 500)
        layout = QVBoxLayout(dialog)
        toolbar = QToolBar()
        editor = RichTextEditor()

        if "<html" in content.lower() or "<b>" in content.lower():
            editor.setHtml(content)
        else:
            editor.setPlainText(content)

        def add_action(label, func):
            btn = QPushButton(label)
            btn.setFixedWidth(40)
            btn.clicked.connect(func)
            toolbar.addWidget(btn)

        add_action("B", lambda: editor.setFontWeight(
            QFont.Weight.Bold if editor.fontWeight() != QFont.Weight.Bold
            else QFont.Weight.Normal
        ))
        add_action("I", lambda: editor.setFontItalic(not editor.fontItalic()))
        add_action("U", lambda: editor.setFontUnderline(not editor.fontUnderline()))

        layout.addWidget(toolbar)
        layout.addWidget(editor)
        btn_save = QPushButton(_tr('template_save_btn'))
        btn_save.clicked.connect(dialog.accept)
        layout.addWidget(btn_save)

        if dialog.exec():
            try:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(editor.toHtml())
            except OSError as e:
                QMessageBox.critical(self, "Error", _tr('template_save_error').format(e))

    def del_template(self):
        item = self.list.currentItem()
        if not item:
            return
        confirm = QMessageBox.question(
            self, "Delete Template",
            _tr('template_delete_confirm').format(item.text()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm == QMessageBox.StandardButton.Yes:
            os.remove(os.path.join(TEMPLATES_DIR, f"{item.text()}.txt"))
            self.load_templates()


class HistoryDialog(QDialog):
    def __init__(self, parent, history_folder):
        super().__init__(parent)
        self.setWindowTitle(_tr('history_title'))
        self.resize(800, 500)
        self.history_folder = history_folder
        self.restored_content = None
        layout = QHBoxLayout(self)

        left_layout = QVBoxLayout()
        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self.load_preview)
        left_layout.addWidget(QLabel(_tr('history_snapshots')))
        left_layout.addWidget(self.list_widget)

        if os.path.exists(self.history_folder):
            for snap in sorted(os.listdir(self.history_folder), reverse=True):
                if snap.endswith(".txt"):
                    self.list_widget.addItem(snap)
        layout.addLayout(left_layout, 1)

        right_layout = QVBoxLayout()
        self.preview_editor = QTextEdit()
        self.preview_editor.setReadOnly(True)
        right_layout.addWidget(QLabel(_tr('history_preview')))
        right_layout.addWidget(self.preview_editor)
        btn_restore = QPushButton(_tr('restore_btn'))
        btn_restore.clicked.connect(self.restore_version)
        right_layout.addWidget(btn_restore)
        layout.addLayout(right_layout, 3)

    def load_preview(self, item):
        path = os.path.join(self.history_folder, item.text())
        try:
            content = read_entry(path)
            if "<html" in content.lower():
                self.preview_editor.setHtml(content)
            else:
                self.preview_editor.setPlainText(content)
        except (OSError, UnicodeDecodeError) as e:
            self.preview_editor.setPlainText(_tr('history_preview_error').format(e))

    def restore_version(self):
        if self.list_widget.currentItem():
            self.restored_content = self.preview_editor.toHtml()
            self.accept()


class OnThisDayDialog(QDialog):
    def __init__(self, parent, open_callback, is_persian=False):
        super().__init__(parent)
        self.open_callback = open_callback
        self.is_persian = is_persian
        self.setWindowTitle(_tr('on_this_day'))
        self.resize(500, 400)
        layout = QVBoxLayout(self)

        if is_persian:
            today_persian = jdatetime.date.today()
            display_date = f"{today_persian.month}/{today_persian.day}"
            layout.addWidget(QLabel(f"خاطرات این روز: {display_date}"))
        else:
            display_date = datetime.now().strftime('%B %d')
            layout.addWidget(QLabel(f"Memories for: {display_date}"))

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self.open_selected)
        layout.addWidget(self.list_widget)
        self.find_entries()

    def find_entries(self):
        today_md = datetime.now().strftime("-%m-%d")
        for root, dirs, files in os.walk(BASE_DIR):
            if any(s in root for s in ['.attachments', '.templates', '.history']):
                continue
            for f in files:
                if f.endswith('.txt') and len(f) > 10:
                    if f[4:10] == today_md:
                        rel = normalize_path(
                            os.path.relpath(os.path.join(root, f), BASE_DIR)
                        )
                        year_greg = f[0:4]
                        if self.is_persian:
                            try:
                                from datetime import datetime as dt
                                greg_date = dt.strptime(f[:10], "%Y-%m-%d").date()
                                persian_year = jdatetime.date.fromgregorian(
                                    date=greg_date
                                ).year
                                year_display = f"سال {persian_year}"
                            except ValueError:
                                year_display = f"سال {year_greg}"
                        else:
                            year_display = f"From {year_greg}"
                        self.list_widget.addItem(f"{year_display}: {rel}")

    def open_selected(self, item):
        rel_path = item.text().split(": ", 1)[1]
        self.accept()
        self.open_callback(rel_path)


class StatisticsDialog(QDialog):
    def __init__(self, parent, stats_data):
        super().__init__(parent)
        self.setWindowTitle(_tr('view_stats'))
        self.resize(700, 500)
        tabs = QTabWidget(self)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)

        # TAB 1: Overview
        over_tab = QWidget()
        over_lay = QVBoxLayout(over_tab)
        stats_group = QGridLayout()
        stats_group.addWidget(QLabel(_tr('stats_folders')), 0, 0)
        stats_group.addWidget(QLabel(str(stats_data['folders'])), 0, 1)
        stats_group.addWidget(QLabel(_tr('stats_entries')), 1, 0)
        stats_group.addWidget(QLabel(str(stats_data['entries'])), 1, 1)
        stats_group.addWidget(QLabel(_tr('stats_words')), 2, 0)
        stats_group.addWidget(QLabel(f"{stats_data['words']:,}"), 2, 1)
        over_lay.addLayout(stats_group)
        over_lay.addWidget(QLabel(_tr('stats_tag_cloud')))
        cloud_lbl = QLabel()
        cloud_lbl.setWordWrap(True)
        cloud_html = ""
        if stats_data['tags']:
            max_freq = max(stats_data['tags'].values())
            for tag, freq in stats_data['tags'].items():
                size = 10 + int((freq / max_freq) * 20)
                cloud_html += f'<span style="font-size: {size}pt; margin-right: 15px;">{tag} ({freq})</span> '
        cloud_lbl.setText(cloud_html)
        over_lay.addWidget(cloud_lbl)
        over_lay.addStretch()
        tabs.addTab(over_tab, _tr('stats_overview'))

        # TAB 2: Activity Graph
        graph_tab = QWidget()
        graph_lay = QVBoxLayout(graph_tab)
        fig = Figure(figsize=(5, 3))
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        months = list(stats_data['graph'].keys())
        counts = list(stats_data['graph'].values())
        ax.bar(months, counts, color='#000080')
        ax.set_title("Entries Per Month (Last 12 Months)")
        ax.set_ylabel("Entries")
        fig.autofmt_xdate()
        graph_lay.addWidget(canvas)
        tabs.addTab(graph_tab, _tr('stats_activity'))

        # TAB 3: Per-Folder Breakdown
        folder_tab = QWidget()
        folder_lay = QVBoxLayout(folder_tab)
        folder_lay.addWidget(QLabel(_tr('stats_by_folder')))
        folder_table = QGridLayout()
        folder_table.addWidget(QLabel(_tr('stats_folder_col')), 0, 0)
        folder_table.addWidget(QLabel(_tr('stats_entries_col')), 0, 1)
        folder_table.addWidget(QLabel(_tr('stats_words_col')), 0, 2)
        folder_data = stats_data.get('folder_stats', {})
        if folder_data:
            sorted_folders = sorted(
                folder_data.items(),
                key=lambda x: x[1]['words'],
                reverse=True
            )
            for row, (folder_name, fstats) in enumerate(sorted_folders, start=1):
                folder_table.addWidget(QLabel(folder_name), row, 0)
                folder_table.addWidget(QLabel(str(fstats['entries'])), row, 1)
                folder_table.addWidget(QLabel(f"{fstats['words']:,}"), row, 2)
        else:
            folder_table.addWidget(QLabel(_tr('stats_no_data')), 1, 0)
        folder_lay.addLayout(folder_table)
        folder_lay.addStretch()
        tabs.addTab(folder_tab, _tr('stats_by_folder'))

        # TAB 4: Mood Distribution
        if stats_data.get('moods'):
            mood_tab = QWidget()
            mood_lay = QVBoxLayout(mood_tab)
            fig2 = Figure(figsize=(5, 3))
            canvas2 = FigureCanvasQTAgg(fig2)
            ax2 = fig2.add_subplot(111)
            mood_labels = list(stats_data['moods'].keys())
            mood_counts = list(stats_data['moods'].values())
            colors = ['#FFD700', '#FF6B6B', '#4ECDC4', '#45B7D1', '#96CEB4',
                      '#FFEAA7', '#DDA0DD', '#98D8C8', '#F7DC6F', '#BB8FCE']
            ax2.pie(mood_counts, labels=mood_labels, autopct='%1.0f%%',
                    colors=colors[:len(mood_counts)])
            ax2.set_title("Mood Distribution")
            mood_lay.addWidget(canvas2)
            tabs.addTab(mood_tab, _tr('stats_moods'))


class DailyPromptDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(_tr('daily_prompt'))
        self.setFixedSize(500, 250)
        layout = QVBoxLayout(self)

        import random
        prompts = WRITING_PROMPTS_FA if CURRENT_LANG == 'fa' else WRITING_PROMPTS_EN
        prompt = random.choice(prompts)

        lbl = QLabel(_tr('daily_prompt_title'))
        lbl.setStyleSheet("font-weight: bold; font-size: 12pt;")
        layout.addWidget(lbl)

        self.prompt_label = QLabel(prompt)
        self.prompt_label.setWordWrap(True)
        self.prompt_label.setStyleSheet("font-size: 14pt; padding: 20px;")
        self.prompt_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.prompt_label)

        btn_layout = QHBoxLayout()
        btn_new = QPushButton(_tr('daily_prompt_new'))
        btn_new.clicked.connect(lambda: self._new_prompt())
        btn_layout.addWidget(btn_new)
        btn_close = QPushButton(_tr('daily_prompt_write'))
        btn_close.clicked.connect(self.accept)
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)

    def _new_prompt(self):
        import random
        prompts = WRITING_PROMPTS_FA if CURRENT_LANG == 'fa' else WRITING_PROMPTS_EN
        self.prompt_label.setText(random.choice(prompts))


class ImageGalleryDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(_tr('gallery_title'))
        self.resize(700, 500)
        layout = QVBoxLayout(self)
        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListWidget.ViewMode.IconMode)
        self.list_widget.setIconSize(QSize(120, 120))
        self.list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list_widget.itemDoubleClicked.connect(self._open_image)
        layout.addWidget(self.list_widget)
        self._load_images()

    def _load_images(self):
        metadata = load_metadata()
        image_exts = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}
        for rel_path, meta in metadata.items():
            for att in meta.get('attachments', []):
                att_path = os.path.join(ATTACHMENTS_DIR, att['id'])
                if os.path.exists(att_path) and os.path.splitext(att['id'])[1].lower() in image_exts:
                    pixmap = QPixmap(att_path)
                    if not pixmap.isNull():
                        icon = QIcon(pixmap.scaled(120, 120, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))
                        item = QListWidgetItem(icon, att['name'])
                        item.setData(Qt.ItemDataRole.UserRole, att_path)
                        self.list_widget.addItem(item)

    def _open_image(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if os.path.exists(path):
            import subprocess
            import sys
            if sys.platform == "linux":
                subprocess.call(["xdg-open", path])
            elif sys.platform == "darwin":
                subprocess.call(["open", path])
            else:
                os.startfile(path)


class AudioNoteDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(_tr('audio_title'))
        self.setFixedSize(350, 150)
        self.recording = False
        self.audio_data = None
        layout = QVBoxLayout(self)
        self.lbl_status = QLabel(_tr('audio_ready'))
        self.lbl_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_status)
        btn_layout = QHBoxLayout()
        self.btn_record = QPushButton(_tr('audio_record'))
        self.btn_record.clicked.connect(self.toggle_record)
        self.btn_play = QPushButton(_tr('audio_play'))
        self.btn_play.setEnabled(False)
        self.btn_play.clicked.connect(self.play_audio)
        self.btn_save = QPushButton(_tr('audio_save'))
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self.accept)
        btn_layout.addWidget(self.btn_record)
        btn_layout.addWidget(self.btn_play)
        btn_layout.addWidget(self.btn_save)
        layout.addLayout(btn_layout)

    def toggle_record(self):
        if not self.recording:
            self.recording = True
            self.btn_record.setText(_tr('audio_stop'))
            self.lbl_status.setText(_tr('audio_recording'))
            QApplication.processEvents()
            try:
                import sounddevice as sd
                import numpy as np
                self.audio_data = sd.rec(int(30 * 44100), samplerate=44100, channels=1, dtype='float32')
            except ImportError:
                QMessageBox.warning(self, "Audio", "sounddevice not installed.\nInstall: pip install sounddevice numpy")
                self.recording = False
                self.btn_record.setText(_tr('audio_record'))
                self.lbl_status.setText(_tr('audio_ready'))
        else:
            self.recording = False
            self.btn_record.setText(_tr('audio_record'))
            try:
                import sounddevice as sd
                sd.stop()
            except ImportError:
                pass
            self.lbl_status.setText(_tr('audio_done'))
            self.btn_play.setEnabled(True)
            self.btn_save.setEnabled(True)

    def play_audio(self):
        if self.audio_data is not None:
            try:
                import sounddevice as sd
                sd.play(self.audio_data, 44100)
            except ImportError:
                pass

    def get_audio_data(self):
        return self.audio_data


class SearchDialog(QDialog):
    def __init__(self, parent, metadata):
        super().__init__(parent)
        self.parent_app = parent
        self.metadata = metadata
        self.setWindowTitle(_tr('search_title'))
        self.resize(600, 400)

        layout = QVBoxLayout(self)
        self.input_search = QLineEdit()
        self.input_search.setPlaceholderText(_tr('search_placeholder'))
        self.input_search.textChanged.connect(self._search)
        layout.addWidget(self.input_search)

        self.results_tree = QTreeWidget()
        self.results_tree.setHeaderLabels([_tr('search_results')])
        self.results_tree.header().setStretchLastSection(True)
        self.results_tree.itemDoubleClicked.connect(self._open_result)
        layout.addWidget(self.results_tree)

        self.input_search.setFocus()

    def _search(self):
        term = self.input_search.text().strip()
        self.results_tree.clear()
        if len(term) < 2:
            return
        results = search_entries(term)
        for rel_path in results:
            meta = self.metadata.get(rel_path, {})
            folder = os.path.dirname(rel_path)
            fname = os.path.basename(rel_path)
            tags = ", ".join(meta.get('tags', []))
            mood = meta.get('mood', '')
            label = f"{fname}  —  {folder}"
            if tags:
                label += f"  [{tags}]"
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.ItemDataRole.UserRole, rel_path)
            self.results_tree.addTopLevelItem(item)

    def _open_result(self, item, col):
        rel_path = item.data(0, Qt.ItemDataRole.UserRole)
        if rel_path:
            from .main_window import JournalApp
            self.parent_app.open_entry_from_relative(rel_path)
            self.accept()


class SyncDialog(QDialog):
    def __init__(self, parent, metadata):
        super().__init__(parent)
        self.parent_app = parent
        self.metadata = metadata
        self.sync_path = ""
        self.setWindowTitle(_tr('sync_title'))
        self.resize(500, 350)
        layout = QVBoxLayout(self)

        # Sync folder selection
        folder_layout = QHBoxLayout()
        self.lbl_path = QLabel(_tr('sync_no_folder'))
        folder_layout.addWidget(self.lbl_path)
        btn_browse = QPushButton(_tr('sync_browse'))
        btn_browse.clicked.connect(self._browse)
        folder_layout.addWidget(btn_browse)
        layout.addLayout(folder_layout)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_export = QPushButton(_tr('sync_export'))
        btn_export.clicked.connect(self._export)
        btn_import = QPushButton(_tr('sync_import'))
        btn_import.clicked.connect(self._import)
        btn_twoway = QPushButton(_tr('sync_twoway'))
        btn_twoway.clicked.connect(self._twoway)
        btn_layout.addWidget(btn_export)
        btn_layout.addWidget(btn_import)
        btn_layout.addWidget(btn_twoway)
        layout.addLayout(btn_layout)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

        # Load saved sync path
        saved = self.metadata.get('__sync__', {}).get('path', '')
        if saved and os.path.isdir(saved):
            self.sync_path = saved
            self.lbl_path.setText(f"Sync: {saved}")

    def _log(self, msg):
        self.log.append(msg)

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Select Sync Folder")
        if path:
            self.sync_path = path
            self.lbl_path.setText(f"Sync: {path}")
            sync_meta = self.metadata.get('__sync__', {})
            sync_meta['path'] = path
            self.metadata['__sync__'] = sync_meta
            save_metadata(self.metadata)

    def _entry_mtime(self, rel_path):
        full = os.path.join(BASE_DIR, rel_path)
        try:
            return os.path.getmtime(full)
        except OSError:
            return 0

    def _export(self):
        if not self.sync_path:
            QMessageBox.warning(self, "Sync", "Select a sync folder first.")
            return
        import shutil
        count = 0
        for rel_path in self.metadata:
            if rel_path.startswith('__'):
                continue
            full = os.path.join(BASE_DIR, rel_path)
            if not os.path.exists(full):
                continue
            try:
                content = read_entry(full)
                md = markdownify.markdownify(content, heading_style="ATX")
                base_name = rel_path.replace('/', '_').replace('\\', '_')[:-4] + ".md"
                dest = os.path.join(self.sync_path, base_name)
                with open(dest, 'w', encoding='utf-8') as f:
                    f.write(md)
                count += 1
            except Exception:
                continue
        self._log(f"Exported {count} entries to {self.sync_path}")

    def _import(self):
        if not self.sync_path:
            QMessageBox.warning(self, "Sync", "Select a sync folder first.")
            return
        count = 0
        for f in os.listdir(self.sync_path):
            if not f.endswith('.md'):
                continue
            try:
                with open(os.path.join(self.sync_path, f), 'r', encoding='utf-8') as fh:
                    md_content = fh.read()
                html = markdown.markdown(md_content, extensions=['extra', 'nl2br'])
                # Determine folder from filename prefix or default to "Imported"
                folder = "Imported"
                # Determine date from filename pattern or use today
                date_str = datetime.now().strftime("%Y-%m-%d")
                if len(f) >= 10 and f[4] == '-' and f[7] == '-':
                    try:
                        datetime.strptime(f[:10], "%Y-%m-%d")
                        date_str = f[:10]
                        folder = "Imported"
                    except ValueError:
                        pass
                os.makedirs(os.path.join(BASE_DIR, folder), exist_ok=True)
                from .models import next_entry_number
                n = next_entry_number(folder, date_str)
                filename = f"{date_str}_{n}.txt"
                full_path = os.path.join(BASE_DIR, folder, filename)
                write_entry(full_path, html)
                rel = normalize_path(os.path.join(folder, filename))
                self.metadata[rel] = {}
                count += 1
            except Exception as e:
                self._log(f"Error importing {f}: {e}")
                continue
        save_metadata(self.metadata)
        self._log(f"Imported {count} entries from {self.sync_path}")

    def _twoway(self):
        if not self.sync_path:
            QMessageBox.warning(self, "Sync", "Select a sync folder first.")
            return
        self._export()
        self._import()
        self._log("Two-way sync complete.")


class NotebookSwitcherDialog(QDialog):
    """Dialog for creating, switching between, and deleting notebooks."""
    switch_requested = None  # set by caller to a callback(name)

    def __init__(self, parent, notebook_manager):
        super().__init__(parent)
        self.nb_mgr = notebook_manager
        self.setWindowTitle("Notebooks")
        self.resize(450, 350)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Your notebooks:"))
        self.list_widget = QListWidget()
        self.refresh_list()
        layout.addWidget(self.list_widget)

        btn_layout = QHBoxLayout()
        btn_new = QPushButton("New Notebook...")
        btn_new.clicked.connect(self.create_notebook)
        btn_switch = QPushButton("Switch To")
        btn_switch.clicked.connect(self.switch_notebook)
        btn_delete = QPushButton("Remove")
        btn_delete.clicked.connect(self.delete_notebook)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_layout.addWidget(btn_new)
        btn_layout.addWidget(btn_switch)
        btn_layout.addWidget(btn_delete)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)

        self._switch_target = None

    def refresh_list(self):
        self.list_widget.clear()
        active = self.nb_mgr.get_active_notebook()
        for nb in self.nb_mgr.list_notebooks():
            label = nb["name"]
            if nb["name"] == active:
                label += "  (active)"
            if nb["has_password"]:
                label += "  🔒"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, nb["name"])
            self.list_widget.addItem(item)

    def create_notebook(self):
        name, ok = QInputDialog.getText(self, "New Notebook", "Notebook name:")
        if not ok or not name:
            return
        if self.nb_mgr.create_notebook(name):
            self.refresh_list()
        else:
            QMessageBox.warning(self, "Error", "A notebook with that name already exists.")

    def switch_notebook(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if name == self.nb_mgr.get_active_notebook():
            return
        reply = QMessageBox.question(
            self, "Switch Notebook",
            f"Switch to '{name}'? The application will restart.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.nb_mgr.switch_to(name)
            self._switch_target = name
            self.accept()

    def delete_notebook(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if name == "default":
            QMessageBox.warning(self, "Cannot Remove", "The default notebook cannot be removed.")
            return
        reply = QMessageBox.question(
            self, "Remove Notebook",
            f"Remove '{name}' from the notebook list?\n\n"
            "The files on disk will NOT be deleted — only the notebook "
            "reference is removed. You can re-add it later by creating a "
            "notebook with the same path.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.nb_mgr.delete_notebook(name)
            self.refresh_list()


class AISettingsDialog(QDialog):
    """Settings dialog for AI provider configuration."""

    def __init__(self, parent, config):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("AI Assistant Settings")
        self.resize(500, 400)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("AI Provider:"))
        self.combo_provider = QComboBox()
        self.combo_provider.addItems(["(disabled)", "Claude (Anthropic)", "OpenAI (GPT)", "Google Gemini", "Ollama (local)"])
        provider = config.get("ai_provider")
        if provider == "claude":
            self.combo_provider.setCurrentIndex(1)
        elif provider == "openai":
            self.combo_provider.setCurrentIndex(2)
        elif provider == "gemini":
            self.combo_provider.setCurrentIndex(3)
        elif provider == "ollama":
            self.combo_provider.setCurrentIndex(4)
        layout.addWidget(self.combo_provider)

        layout.addWidget(QLabel("API Key:"))
        self.input_key = QLineEdit()
        self.input_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.input_key.setPlaceholderText("Paste your API key here...")
        # Decrypt stored key if present
        from .crypto import crypto
        stored = config.get("ai_api_key")
        if stored and crypto.is_unlocked():
            try:
                # stored key is encrypted with the session key
                self.input_key.setText(crypto.decrypt(stored))
            except Exception:
                pass
        layout.addWidget(self.input_key)

        layout.addWidget(QLabel("Model (optional override):"))
        self.input_model = QLineEdit()
        self.input_model.setPlaceholderText("e.g. claude-sonnet-4-20250514, gpt-4o, gemini-1.5-pro")
        self.input_model.setText(config.get("ai_model") or "")
        layout.addWidget(self.input_model)

        layout.addWidget(QLabel("Base URL (for Ollama or custom endpoints):"))
        self.input_base_url = QLineEdit()
        self.input_base_url.setPlaceholderText("e.g. http://localhost:11434")
        self.input_base_url.setText(config.get("ai_base_url") or "")
        layout.addWidget(self.input_base_url)

        btn_layout = QHBoxLayout()
        btn_save = QPushButton("Save")
        btn_save.clicked.connect(self.save)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_save)
        btn_layout.addWidget(btn_cancel)
        layout.addLayout(btn_layout)

    def save(self):
        idx = self.combo_provider.currentIndex()
        provider = [None, "claude", "openai", "gemini", "ollama"][idx]
        self.config["ai_provider"] = provider
        from .crypto import crypto
        key = self.input_key.text().strip()
        if key and crypto.is_unlocked():
            self.config["ai_api_key"] = crypto.encrypt(key)
        elif not key:
            self.config["ai_api_key"] = None
        self.config["ai_model"] = self.input_model.text().strip() or None
        self.config["ai_base_url"] = self.input_base_url.text().strip() or None
        from .config import save_config
        save_config(self.config)
        self.accept()


class AskJournalDialog(QDialog):
    """Dialog for asking questions about your journal entries."""

    def __init__(self, parent, config, metadata, fetch_answer_fn):
        super().__init__(parent)
        self.config = config
        self.metadata = metadata
        self.fetch_answer = fetch_answer_fn
        self.setWindowTitle("Ask Your Journal")
        self.resize(600, 500)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Ask a question about your past entries:"))
        self.input_question = QLineEdit()
        self.input_question.setPlaceholderText("e.g. What did I write about my goals last month?")
        self.input_question.returnPressed.connect(self.ask)
        layout.addWidget(self.input_question)

        self.btn_ask = QPushButton("Ask")
        self.btn_ask.clicked.connect(self.ask)
        layout.addWidget(self.btn_ask)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.lbl_status = QLabel("")
        layout.addWidget(self.lbl_status)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output)

    def ask(self):
        question = self.input_question.text().strip()
        if not question:
            return
        provider = self.config.get("ai_provider")
        if not provider:
            QMessageBox.warning(self, "AI Not Configured",
                                "Please configure an AI provider in Settings → AI Assistant first.")
            return
        self.btn_ask.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)  # indeterminate
        self.lbl_status.setText("Searching entries and querying AI...")
        QApplication.processEvents()

        try:
            answer = self.fetch_answer(question)
            self.output.setHtml(answer)
            self.lbl_status.setText("Done.")
        except Exception as e:
            self.lbl_status.setText(f"Error: {e}")
            self.output.setPlainText(f"An error occurred:\n\n{e}")
        finally:
            self.btn_ask.setEnabled(True)
            self.progress.setVisible(False)