# widgets.py — Reusable Qt widgets with no business logic.
# Depends on: i18n (for CURRENT_LANG), PyQt6

import base64
import re

import jdatetime

from PyQt6.QtWidgets import QTextEdit, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QGridLayout
from PyQt6.QtCore import Qt, pyqtSignal, QByteArray, QBuffer, QIODevice
from PyQt6.QtGui import QFont

from .i18n import CURRENT_LANG


class RichTextEditor(QTextEdit):
    """QTextEdit with drag-and-drop image support and auto URL linking."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setAcceptRichText(True)

    def canInsertFromMimeData(self, source):
        return True if source.hasImage() or source.hasUrls() else super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasImage():
            image = source.imageData()
            ba = QByteArray()
            buffer = QBuffer(ba)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            self.textCursor().insertHtml(
                f'<br><img src="data:image/png;base64,{ba.toBase64().data().decode()}" width="400"><br>'
            )
            return

        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    if path.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp')):
                        try:
                            with open(path, "rb") as f:
                                b64 = base64.b64encode(f.read()).decode()
                            ext = path.lower().split('.')[-1]
                            mime = "image/jpeg" if ext in ('jpg', 'jpeg') else f"image/{ext}"
                            self.textCursor().insertHtml(
                                f'<br><img src="data:{mime};base64,{b64}" width="400"><br>'
                            )
                        except Exception:
                            pass
                        return
                self.textCursor().insertHtml(
                    f'<a href="{url.toString()}">{url.toString()}</a> '
                )
            return

        if source.hasText():
            text = source.text().strip()
            if re.match(r'^https?://[^\s]+$', text):
                self.textCursor().insertHtml(f'<a href="{text}">{text}</a> ')
                return

        super().insertFromMimeData(source)


class PersianCalendarWidget(QWidget):
    """A fully custom Jalali (Persian/Solar Hijri) calendar widget."""

    dateChanged = pyqtSignal(str)   # Emits Gregorian date string "YYYY-MM-DD"
    monthChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.display_date = jdatetime.date.today()
        self.selected_date = self.display_date
        self.accent_color = "#000080"
        self.heatmap_data = {}
        self.init_ui()

    def set_heatmap(self, data_dict):
        self.heatmap_data = data_dict
        self.build_grid()

    def init_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.header_frame = QWidget()
        self.header_frame.setObjectName("CalHeader")
        header_layout = QHBoxLayout(self.header_frame)
        header_layout.setContentsMargins(5, 5, 5, 5)

        self.lbl_month_year = QLabel()
        self.lbl_month_year.setObjectName("CalMonthYear")
        self.lbl_month_year.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_1 = QPushButton("◀")
        btn_1.setObjectName("CalNavBtn")
        btn_1.setFixedSize(30, 30)
        btn_2 = QPushButton("▶")
        btn_2.setObjectName("CalNavBtn")
        btn_2.setFixedSize(30, 30)

        if CURRENT_LANG == 'fa':
            btn_1.clicked.connect(self.next_month)
            btn_2.clicked.connect(self.prev_month)
            header_layout.addWidget(btn_2)
            header_layout.addWidget(self.lbl_month_year)
            header_layout.addWidget(btn_1)
        else:
            btn_1.clicked.connect(self.prev_month)
            btn_2.clicked.connect(self.next_month)
            header_layout.addWidget(btn_1)
            header_layout.addWidget(self.lbl_month_year)
            header_layout.addWidget(btn_2)

        self.layout.addWidget(self.header_frame)

        self.grid_frame = QWidget()
        self.grid_frame.setObjectName("CalGrid")
        self.grid_layout = QGridLayout(self.grid_frame)
        self.grid_layout.setSpacing(2)
        self.layout.addWidget(self.grid_frame)

        self.day_buttons = []
        self.build_grid()

    def build_grid(self):
        for btn in self.day_buttons:
            btn.deleteLater()
        self.day_buttons.clear()

        self.lbl_month_year.setText(
            f"{jdatetime.date.j_months_fa[self.display_date.month - 1]} {self.display_date.year}"
        )

        days_of_week = (
            ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه"]
            if CURRENT_LANG == 'fa'
            else ["جمعه", "پنج‌شنبه", "چهارشنبه", "سه‌شنبه", "دوشنبه", "یکشنبه", "شنبه"]
        )

        for col, day in enumerate(days_of_week):
            lbl = QLabel(day)
            lbl.setObjectName("CalDayHeader")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid_layout.addWidget(lbl, 0, col)

        first_day = jdatetime.date(self.display_date.year, self.display_date.month, 1)
        start_weekday = first_day.weekday()
        num_days = (
            31 if self.display_date.month <= 6
            else 30 if self.display_date.month <= 11
            else (30 if self.display_date.isleap() else 29)
        )

        col = start_weekday if CURRENT_LANG == 'fa' else (6 - start_weekday)
        row = 1

        for day in range(1, num_days + 1):
            btn = QPushButton(str(day))
            btn.setObjectName("CalDayBtn")
            btn.setSizePolicy(
                btn.sizePolicy().Policy.Expanding,
                btn.sizePolicy().Policy.Expanding
            )

            current_date_str = jdatetime.date(
                self.display_date.year, self.display_date.month, day
            ).togregorian().strftime("%Y-%m-%d")

            css = ""
            is_selected = (
                self.selected_date and
                self.selected_date.year == self.display_date.year and
                self.selected_date.month == self.display_date.month and
                self.selected_date.day == day
            )

            if is_selected:
                css = f"background-color: {self.accent_color}; color: white; font-weight: bold; border-radius: 4px;"
            else:
                count = self.heatmap_data.get(current_date_str, 0)
                if count > 0:
                    bg = "#4682B4" if count <= 2 else "#0000CD" if count <= 4 else "#191970"
                    css = f"background-color: {bg}; color: white; border-radius: 4px;"

            if css:
                btn.setStyleSheet(css)

            btn.clicked.connect(lambda checked, d=day: self.select_day(d))
            self.grid_layout.addWidget(btn, row, col)
            self.day_buttons.append(btn)

            if CURRENT_LANG == 'fa':
                col += 1
                if col > 6:
                    col = 0
                    row += 1
            else:
                col -= 1
                if col < 0:
                    col = 6
                    row += 1

    def select_day(self, day):
        self.selected_date = jdatetime.date(
            self.display_date.year, self.display_date.month, day
        )
        self.build_grid()
        self.dateChanged.emit(self.selected_date.togregorian().strftime("%Y-%m-%d"))

    def prev_month(self):
        month = self.display_date.month - 1
        year = self.display_date.year
        if month < 1:
            month = 12
            year -= 1
        self.display_date = jdatetime.date(year, month, 1)
        self.build_grid()
        self.monthChanged.emit()

    def next_month(self):
        month = self.display_date.month + 1
        year = self.display_date.year
        if month > 12:
            month = 1
            year += 1
        self.display_date = jdatetime.date(year, month, 1)
        self.build_grid()
        self.monthChanged.emit()

    def set_date_from_gregorian(self, date_str):
        from datetime import datetime
        dt = datetime.strptime(date_str, "%Y-%m-%d").date()
        self.selected_date = jdatetime.date.fromgregorian(date=dt)
        self.display_date = jdatetime.date(
            self.selected_date.year, self.selected_date.month, 1
        )
        self.build_grid()