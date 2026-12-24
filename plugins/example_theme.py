"""Пример плагина PhdBlender: статистика текста и оформления.

Показывает полный набор точек расширения UI: вкладка с живой
статистикой текста, кнопка панели инструментов, QSS-темы оформления
и преобразование текста статьи. Скопируйте этот файл как шаблон
своего плагина в каталог plugins/ (или ~/.phdblender/plugins).
"""
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

PLUGIN_META = {
    "name": "Статистика и темы",
    "version": "1.0",
    "description": "вкладка со счётчиком слов, темы «Сепия»/«Тёмная»",
}

SEPIA_THEME = """
QWidget { background-color: #fdf6e3; color: #3b3a36; }
QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget, QTableWidget {
    background-color: #fffbf0; color: #3b3a36; }
"""

DARK_THEME = """
QWidget { background-color: #2b2b2b; color: #dddddd; }
QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget, QTableWidget {
    background-color: #232323; color: #dddddd; }
"""


class TextStatsWidget(QWidget):
    """Живая статистика текста статьи из редактора."""

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self._editor = editor
        self.label = QLabel()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Статистика статьи:"))
        layout.addWidget(self.label)
        layout.addStretch()
        editor.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        text = self._editor.toPlainText()
        words = len(text.split()) if text.strip() else 0
        self.label.setText(f"Слов: {words}\nСимволов: {len(text)}\n"
                           f"Строк: {text.count(chr(10)) + 1 if text else 0}")


def register(api):
    api.register_theme("Сепия", SEPIA_THEME)
    api.register_theme("Тёмная", DARK_THEME)
    api.register_tab("Статистика текста",
                     lambda window: TextStatsWidget(window.editor))
    api.register_toolbar_action(
        "ВЕРХНИЙ РЕГИСТР",
        lambda window: window.editor.setPlainText(
            window.editor.toPlainText().upper()))
    api.register_text_transform("верхний регистр", str.upper)
