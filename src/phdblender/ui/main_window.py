"""Main split-panel window of PhdBlender.

Left  - the article editor: Markdown text (saved to .md/.txt), figures,
        bibliography and the template formatting rules (SQLite, editable).
Right - the assessment panel: circular gauges for relevance, novelty and
        borrowing percent, a detailed breakdown and a downloadable report.
"""
import os
import re
import shutil
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QFont
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import metrics, plugins, roles, rules_db
from ..docstore import get_cache
from ..generator import generate_skeleton
from ..md2docx import check_figures, convert_markdown
from .ai_panel import AIPanel
from .dissertation_panel import DissertationPanel
from .format_panel import FormatPanel
from .ip_panel import IPDocsPanel
from .score_widgets import ScoreBoard

DEFAULT_DB = os.environ.get("PHDBLENDER_DB", "data/vak_rules.db")
IMAGE_FILTER = "Изображения (*.png *.jpg *.jpeg *.tif *.tiff *.bmp);;Все файлы (*)"
DOC_FILTER = ("Статьи (*.md *.txt);;Markdown (*.md);;Текст (*.txt)"
              ";;Все файлы (*)")


class ReferenceDialog(QDialog):
    """Compose one bibliography entry from a GOST pattern of the rule base."""

    def __init__(self, reference_types, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новый источник")
        self.resize(640, 320)
        layout = QVBoxLayout(self)

        self.type_combo = QComboBox()
        for ref in reference_types:
            self.type_combo.addItem(ref["type_name"], userData=ref["pattern"])
        layout.addWidget(QLabel("Тип источника (шаблон ГОСТ из SQLite):"))
        layout.addWidget(self.type_combo)

        self.entry_edit = QPlainTextEdit()
        self.entry_edit.setPlainText(self.type_combo.currentData() or "")
        layout.addWidget(QLabel("Описание источника (можно отредактировать):"))
        layout.addWidget(self.entry_edit)

        self.type_combo.currentIndexChanged.connect(
            lambda: self.entry_edit.setPlainText(self.type_combo.currentData() or ""))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def entry_text(self):
        return self.entry_edit.toPlainText().strip()


class MainWindow(QMainWindow):
    def __init__(self, db_path=DEFAULT_DB, plugin_paths=None):
        super().__init__()
        self.setWindowTitle("PhdBlender — редактор статьи ВАК")
        self.resize(1320, 820)
        self.db_path = Path(db_path)
        self.conn = rules_db.init_db(self.db_path)
        self.current_path = None
        self.last_result = None
        self._profiles = rules_db.profiles(self.conn) or ["template", "journal"]
        self.role_profile = roles.default_profile()
        self.plugin_manager = plugins.PluginManager(
            search_paths=plugin_paths if plugin_paths is not None
            else plugins.default_plugin_dirs())
        self._plugin_tabs = []

        self._build_toolbar()
        self._build_splitter()
        self.statusBar().showMessage(f"База правил: {self.db_path}")

        self.reload_rules_table()
        self.reload_bibliography_list()
        self.reload_figure_list()
        self.refresh_metrics(animate=False)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(600)
        self._debounce.timeout.connect(self._on_text_changed)
        self.editor.textChanged.connect(self._debounce.start)

        self._apply_role_permissions()
        self._load_plugins()

    def _on_text_changed(self):
        self.refresh_metrics()

    # ------------------------------------------------------------- toolbar

    def _build_toolbar(self):
        bar = QToolBar("main")
        bar.setMovable(False)
        self.addToolBar(bar)
        self.toolbar = bar

        for text, slot in (
                ("Открыть…", self.open_document),
                ("Сохранить", self.save_document),
                ("Сохранить как…", self.save_document_as),
                ("Скелет из шаблона", self.load_skeleton_interactive),
                ("Конвертировать в Word", self.convert_to_word),
                ("ИИ-генерация", self.show_ai_tab),
        ):
            action = QAction(text, self)
            action.triggered.connect(slot)
            bar.addAction(action)

        bar.addSeparator()
        bar.addWidget(QLabel("  Профиль правил: "))
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(self._profiles)
        if "journal" in self._profiles:
            self.profile_combo.setCurrentText("journal")
        self.profile_combo.currentTextChanged.connect(self.reload_rules_table)
        bar.addWidget(self.profile_combo)

        bar.addSeparator()
        bar.addWidget(QLabel("  Роль: "))
        self.role_combo = QComboBox()
        for role in roles.Role:
            self.role_combo.addItem(roles.ROLE_LABELS[role], userData=role)
        self.role_combo.currentIndexChanged.connect(self._on_role_changed)
        bar.addWidget(self.role_combo)

        bar.addSeparator()
        self.plugin_menu_button = QToolButton()
        self.plugin_menu_button.setText("Плагины")
        self.plugin_menu_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(self.plugin_menu_button)

    # ------------------------------------------------------------ splitter

    def _build_splitter(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)
        splitter.addWidget(self._build_editor_panel())
        splitter.addWidget(self._build_assessment_panel())
        splitter.setSizes([840, 480])

    def _build_editor_panel(self):
        self.tabs = QTabWidget()

        # --- text tab ---
        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont("Consolas", 10))
        self.editor.setPlaceholderText(
            "Пишите статью в Markdown: заголовки #/##, **текст**,"
            " ![Рисунок 1](figures/fig.png), таблицы |...|, формулы \\[...\\]")
        text_widget = QWidget()
        text_layout = QVBoxLayout(text_widget)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.addWidget(self.editor)
        buttons = QHBoxLayout()
        for text, slot in (
                ("Добавить текст из файла…", self.insert_text_file),
                ("Добавить раздел…", self.add_section),
                ("Добавить рисунок…", self.add_figure_interactive),
                ("Добавить источник…", self.add_reference_interactive),
                ("Очистить", lambda: self.editor.clear()),
        ):
            button = QPushButton(text)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch()
        text_layout.addLayout(buttons)
        self.tabs.addTab(text_widget, "Текст (.md / .txt)")

        # --- AI generation tab ---
        self.ai_panel = AIPanel(
            self.editor,
            cache=get_cache(path=str(self.db_path.with_name("llm_cache.json"))))
        self.tabs.addTab(self.ai_panel, "ИИ-генерация")

        # --- registrations & patents tab ---
        self.ip_panel = IPDocsPanel(self.editor)
        self.tabs.addTab(self.ip_panel, "Регистрации и патенты")

        # --- dissertation assembly tab ---
        self.dissertation_panel = DissertationPanel(self)
        self.tabs.addTab(self.dissertation_panel, "Диссертация")

        # --- docx formatting tab ---
        self.format_panel = FormatPanel(self)
        self.format_panel.reload_profiles(self._profiles)
        self.tabs.addTab(self.format_panel, "Форматирование DOCX")

        # --- figures tab ---
        self.figures_list = QListWidget()
        fig_widget = QWidget()
        fig_layout = QVBoxLayout(fig_widget)
        fig_layout.addWidget(QLabel("Рисунки статьи (пути из Markdown):"))
        fig_layout.addWidget(self.figures_list)
        fig_buttons = QHBoxLayout()
        add_button = QPushButton("Добавить рисунок…")
        add_button.clicked.connect(self.add_figure_interactive)
        refresh_button = QPushButton("Обновить список")
        refresh_button.clicked.connect(self.reload_figure_list)
        check_button = QPushButton("Проверить целостность")
        check_button.clicked.connect(self.check_figures_interactive)
        fig_buttons.addWidget(add_button)
        fig_buttons.addWidget(refresh_button)
        fig_buttons.addWidget(check_button)
        fig_buttons.addStretch()
        fig_layout.addLayout(fig_buttons)
        self.tabs.addTab(fig_widget, "Рисунки")

        # --- bibliography tab ---
        self.references_list = QListWidget()
        ref_widget = QWidget()
        ref_layout = QVBoxLayout(ref_widget)
        ref_layout.addWidget(QLabel("Список литературы (нумерация сквозная):"))
        ref_layout.addWidget(self.references_list)
        ref_buttons = QHBoxLayout()
        add_ref = QPushButton("Добавить источник…")
        add_ref.clicked.connect(self.add_reference_interactive)
        refresh_ref = QPushButton("Обновить список")
        refresh_ref.clicked.connect(self.reload_bibliography_list)
        ref_buttons.addWidget(add_ref)
        ref_buttons.addWidget(refresh_ref)
        ref_buttons.addStretch()
        ref_layout.addLayout(ref_buttons)
        self.tabs.addTab(ref_widget, "Литература")

        # --- rules tab ---
        self.rules_table = QTableWidget(0, 4)
        self.rules_table.setHorizontalHeaderLabels(
            ["Категория", "Параметр", "Значение", "Описание"])
        self.rules_table.horizontalHeader().setStretchLastSection(True)
        rules_widget = QWidget()
        rules_layout = QVBoxLayout(rules_widget)
        rules_layout.addWidget(QLabel(
            "Правила оформления из шаблона (SQLite). Значение можно"
            " отредактировать и сохранить обратно:"))
        rules_layout.addWidget(self.rules_table)
        rules_buttons = QHBoxLayout()
        save_rules = QPushButton("Сохранить изменения в SQLite")
        save_rules.clicked.connect(self.save_rules_table)
        reload_rules = QPushButton("Перечитать из SQLite")
        reload_rules.clicked.connect(self.reload_rules_table)
        rules_buttons.addWidget(save_rules)
        rules_buttons.addWidget(reload_rules)
        rules_buttons.addStretch()
        rules_layout.addLayout(rules_buttons)
        self.tabs.addTab(rules_widget, "Правила (шаблон)")

        self.tabs.currentChanged.connect(self._on_tab_changed)
        return self.tabs

    def _build_assessment_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)

        self.score_board = ScoreBoard()
        group = QGroupBox("Оценка статьи")
        group_layout = QVBoxLayout(group)
        group_layout.addWidget(self.score_board)
        layout.addWidget(group)

        self.details_view = QTextBrowser()
        layout.addWidget(QLabel("Подробности оценки:"))
        layout.addWidget(self.details_view, stretch=1)

        self.report_path_edit = QLineEdit()
        self.report_path_edit.setReadOnly(True)
        self.report_path_edit.setPlaceholderText(
            "Файл отчёта появится после кнопки «Скачать отчёт…»")
        report_row = QHBoxLayout()
        report_row.addWidget(QLabel("Отчёт:"))
        report_row.addWidget(self.report_path_edit, stretch=1)
        open_report = QPushButton("Открыть файл")
        open_report.clicked.connect(self.open_report_file)
        report_row.addWidget(open_report)
        layout.addLayout(report_row)

        buttons = QHBoxLayout()
        self.recount_button = QPushButton("Пересчитать")
        self.recount_button.clicked.connect(lambda: self.refresh_metrics())
        self.download_button = QPushButton("Скачать отчёт…")
        self.download_button.clicked.connect(self.download_report)
        buttons.addWidget(self.recount_button)
        buttons.addWidget(self.download_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        return panel

    # ------------------------------------------------------- file actions

    def open_document(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть статью", "", DOC_FILTER)
        if path:
            self.load_file(Path(path))

    def load_file(self, path):
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        self.editor.setPlainText(text)
        self.current_path = Path(path)
        self.setWindowTitle(f"PhdBlender — {self.current_path.name}")
        self.reload_figure_list()
        self.reload_bibliography_list()
        self.refresh_metrics(animate=False)

    def save_document(self):
        if self.current_path is None:
            return self.save_document_as()
        self._write_document(self.current_path)
        return True

    def save_document_as(self):
        suggested = self.current_path.name if self.current_path else "vak_article.md"
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить статью", suggested, DOC_FILTER)
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() not in (".md", ".txt"):
            target = target.with_suffix(".md")
        self._write_document(target)
        self.current_path = target
        self.setWindowTitle(f"PhdBlender — {target.name}")
        return True

    def _write_document(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.editor.toPlainText(), encoding="utf-8")
        self.statusBar().showMessage(f"Сохранено: {path}", 5000)

    def insert_text_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Добавить текст в статью", "", DOC_FILTER)
        if not path:
            return
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        self.editor.appendPlainText("\n" + text)

    def add_section(self):
        title, ok = QInputDialog.getText(self, "Новый раздел", "Заголовок раздела:")
        if ok and title.strip():
            self.editor.appendPlainText(f"\n## {title.strip()}\n")

    def load_skeleton_interactive(self):
        if self.editor.toPlainText().strip():
            answer = QMessageBox.question(
                self, "Загрузить скелет",
                "Заменить текущий текст скелетом статьи из шаблона?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.editor.setPlainText(self.skeleton_text())

    def skeleton_text(self):
        return generate_skeleton(self.conn, profile=self.current_profile())

    def convert_to_word(self):
        text = self.editor.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "Пусто", "Сначала напишите или загрузите текст.")
            return None
        base_dir = self.current_path.parent if self.current_path else Path.cwd()
        self.save_document()
        out = (self.current_path.with_suffix(".docx") if self.current_path
               else base_dir / "vak_article.docx")
        convert_markdown(text, out, self.conn, profile=self.current_profile(),
                         base_dir=base_dir)
        self.statusBar().showMessage(f"Word-документ сохранён: {out}", 8000)
        return out

    def current_profile(self):
        return self.profile_combo.currentText()

    # ------------------------------------------------------ role permissions

    def _on_role_changed(self, index):
        role = self.role_combo.itemData(index)
        if role is None:
            return
        self.role_profile = roles.get_profile(role)
        self._apply_role_permissions()
        self.statusBar().showMessage(
            f"Роль: {roles.ROLE_LABELS[role]} — "
            f"{len(self.role_profile.features)} доступных функций", 6000)

    def _apply_role_permissions(self):
        """Показать/скрыть и разрешить/запретить функции по роли.

        Студент: редактор, рисунки, литература, конвертация в Word,
        форматирование .docx и просмотр правил. Аспирант: полный доступ —
        плюс правка правил в SQLite, ИИ-генерация, регистрации и патенты,
        сборка диссертации и выгрузка отчёта.
        """
        if not hasattr(self, "tabs"):
            return
        tab_permissions = {
            "ИИ-генерация": "ai_generation",
            "Регистрации и патенты": "ip_docs",
            "Диссертация": "dissertation",
        }
        for i in range(self.tabs.count()):
            feature = tab_permissions.get(self.tabs.tabText(i))
            if feature:
                self._set_tab_visible(i, self.role_profile.can(feature))
        self.format_panel.format_button.setEnabled(
            self.role_profile.can("format_docx"))

        editable = self.role_profile.can("edit_rules")
        self.rules_table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked
            | QTableWidget.EditTrigger.EditKeyPressed
            | QTableWidget.EditTrigger.AnyKeyPressed
            if editable else QTableWidget.EditTrigger.NoEditTriggers)
        for button in self._find_layout_buttons(self.tabs):
            if button.text() == "Сохранить изменения в SQLite":
                button.setEnabled(editable)
        if hasattr(self, "download_button"):
            self.download_button.setEnabled(self.role_profile.can("reports"))
        for action in self.toolbar.actions():
            if action.text() == "ИИ-генерация":
                action.setEnabled(self.role_profile.can("ai_generation"))
        for index, feature in getattr(self, "_plugin_tabs", []):
            visible = feature is None or self.role_profile.can(feature)
            self._set_tab_visible(index, visible)

    def _set_tab_visible(self, index, visible):
        self.tabs.setTabVisible(index, visible)

    @staticmethod
    def _find_layout_buttons(widget):
        return widget.findChildren(QPushButton)

    # -------------------------------------------------------------- plugins

    def _load_plugins(self):
        """Загрузить плагины и применить их регистрации к окну."""
        self.plugin_manager.load_all()
        self._apply_plugin_registrations()

    def _apply_plugin_registrations(self):
        manager = self.plugin_manager
        for registration in manager.tab_registrations:
            try:
                widget = registration.factory(self)
            except Exception as exc:  # noqa: BLE001 — вкладка не роняет окно
                manager.errors.append(plugins.PluginLoadError(
                    registration.plugin,
                    f"вкладка «{registration.title}»: {exc}"))
                continue
            if widget is None:
                continue
            index = self.tabs.addTab(widget, registration.title)
            self._plugin_tabs.append((index, registration.required_feature))
        for registration in manager.action_registrations:
            callback = registration.callback

            def run(callback=callback):
                try:
                    callback(self)
                except Exception as exc:  # noqa: BLE001
                    self.statusBar().showMessage(f"Ошибка плагина: {exc}", 6000)
            self.toolbar.addAction(registration.label, run)
        self._build_plugin_menu()
        self._apply_role_permissions()

    def _build_plugin_menu(self):
        menu = QMenu(self)
        themes_menu = menu.addMenu("Оформление")
        themes_menu.addAction("По умолчанию", lambda: self.apply_theme(""))
        for name in self.plugin_manager.themes:
            themes_menu.addAction(
                name, lambda checked=False, theme_name=name:
                self.apply_theme(theme_name))
        transforms_menu = menu.addMenu("Преобразования текста")
        for name, function in self.plugin_manager.text_transforms.items():
            transforms_menu.addAction(
                name, lambda checked=False, fn=function:
                self._apply_text_transform(fn))
        menu.addSeparator()
        menu.addAction("О загруженных плагинах…", self.show_plugins_info)
        self.plugin_menu_button.setMenu(menu)

    def apply_theme(self, name):
        """Применить оформление плагина (QSS) или сбросить на обычный."""
        stylesheet = self.plugin_manager.themes.get(name, "")
        self.setStyleSheet(stylesheet)
        self.statusBar().showMessage(
            f"Оформление: {name or 'По умолчанию'}", 4000)

    def _apply_text_transform(self, function):
        try:
            text = function(self.editor.toPlainText())
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"Ошибка преобразования: {exc}", 6000)
            return
        self.editor.setPlainText(text)

    def show_plugins_info(self):
        manager = self.plugin_manager
        lines = [f"Загружено плагинов: {len(manager.plugins)}"]
        for info in manager.plugins:
            description = f" — {info.description}" if info.description else ""
            lines.append(f"  • {info.name} {info.version}{description}")
        if manager.errors:
            lines.append(f"Ошибок загрузки: {len(manager.errors)}")
            for error in manager.errors:
                lines.append(f"  ! {error.path}: {error.message}")
        if not manager.plugins and not manager.errors:
            lines.append("Положите .py файл в каталог plugins/ и "
                         "перезапустите программу.")
        QMessageBox.information(self, "Плагины PhdBlender", "\n".join(lines))

    # ------------------------------------------------------------ figures

    def add_figure_interactive(self):
        start = "figures" if Path("figures").is_dir() else ""
        path, _ = QFileDialog.getOpenFileName(self, "Добавить рисунок", start,
                                              IMAGE_FILTER)
        if path:
            self.insert_figure(Path(path))

    def insert_figure(self, source):
        source = Path(source)
        count = len(self._figure_matches()) + 1
        if self.current_path is not None:
            figures_dir = self.current_path.parent / "figures"
            figures_dir.mkdir(exist_ok=True)
            target = figures_dir / source.name
            if source.resolve() != target.resolve():
                shutil.copy2(source, target)
            reference = (Path("figures") / source.name).as_posix()
        else:
            reference = source.resolve().as_posix()
            self.statusBar().showMessage(
                "Статья ещё не сохранена — рисунок вставлен абсолютным путём", 6000)
        self.editor.appendPlainText(
            f"\n![Рисунок {count}]({reference})\n\n"
            f"**Рисунок {count} — подпись к рисунку**\n")
        return reference

    def _figure_matches(self):
        return re.findall(r"^!\[.*?\]\((.+?)\)\s*$",
                          self.editor.toPlainText(), re.MULTILINE)

    def reload_figure_list(self):
        self.figures_list.clear()
        base_dir = self.current_path.parent if self.current_path else Path.cwd()
        for _alt, reference, exists, _path in check_figures(
                self.editor.toPlainText(), base_dir=base_dir):
            item = QListWidgetItem(reference + ("  [не найден]" if not exists else ""))
            if not exists:
                item.setForeground(QColor(Qt.GlobalColor.red))
            self.figures_list.addItem(item)

    def check_figures_interactive(self):
        base_dir = self.current_path.parent if self.current_path else Path.cwd()
        results = check_figures(self.editor.toPlainText(), base_dir=base_dir)
        if not results:
            QMessageBox.information(self, "Рисунки", "В тексте нет рисунков.")
            return
        missing = [ref for _alt, ref, exists, _path in results if not exists]
        if missing:
            QMessageBox.warning(
                self, "Битые рисунки",
                "Не найдены файлы рисунков:\n" + "\n".join(f"  • {m}" for m in missing))
        else:
            QMessageBox.information(
                self, "Рисунки", f"Все рисунки ({len(results)}) найдены — файлы на месте.")

    # -------------------------------------------------------- references

    def add_reference_interactive(self):
        dialog = ReferenceDialog(rules_db.get_reference_types(self.conn), self)
        if dialog.exec():
            entry = dialog.entry_text()
            if entry:
                self.append_reference(entry)

    def append_reference(self, entry):
        text = self.editor.toPlainText()
        number = len(metrics.reference_entries(text)) + 1
        match = metrics._REF_SECTION_RE.search(text)
        if match:
            rest = text[match.end():]
            nxt = re.search(r"(?m)^\s*#{1,3}\s", rest)
            insert_at = match.end() + (nxt.start() if nxt else len(rest))
            text = (text[:insert_at].rstrip() + f"\n{number}. {entry}\n"
                    + text[insert_at:])
        else:
            text = text.rstrip() + f"\n\n## Список литературы\n\n{number}. {entry}\n"
        self.editor.setPlainText(text)
        self.reload_bibliography_list()
        return number

    def reload_bibliography_list(self):
        self.references_list.clear()
        self.references_list.addItems(
            metrics.reference_entries(self.editor.toPlainText()))

    # -------------------------------------------------------------- rules

    def reload_rules_table(self):
        rows = []
        for category, values in rules_db.get_rules(
                self.conn, self.current_profile()).items():
            for name, value in values.items():
                description = rules_db.get_rule_description(
                    self.conn, self.current_profile(), category, name)
                rows.append((category, name, value, description))
        self.rules_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                self.rules_table.setItem(i, j, QTableWidgetItem(str(cell)))

    def save_rules_table(self):
        denied = self.role_profile.check("edit_rules")
        if denied.reason:
            self.statusBar().showMessage(
                f"Сохранение правил отклонено: {denied.reason}", 6000)
            return None
        profile = self.current_profile()
        for i in range(self.rules_table.rowCount()):
            category = self.rules_table.item(i, 0).text()
            name = self.rules_table.item(i, 1).text()
            value = self.rules_table.item(i, 2).text()
            rules_db.set_rule(self.conn, profile, category, name, value)
        self.statusBar().showMessage(
            f"Правила профиля «{profile}» сохранены в {self.db_path}", 6000)
        return True

    def _on_tab_changed(self, index):
        if self.tabs.tabText(index) == "Литература":
            self.reload_bibliography_list()
        elif self.tabs.tabText(index) == "Рисунки":
            self.reload_figure_list()

    def show_ai_tab(self):
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == "ИИ-генерация":
                self.tabs.setCurrentIndex(i)
                break

    # ------------------------------------------------------------- metrics

    def load_corpus(self):
        docs = []
        base = Path.cwd() / "data" / "papers"
        for path in base.rglob("*.md"):
            if self.current_path and path.resolve() == self.current_path.resolve():
                continue
            try:
                docs.append(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
        return docs

    def refresh_metrics(self, animate=True):
        text = self.editor.toPlainText()
        result = metrics.analyze(text, corpus_texts=self.load_corpus())
        self.last_result = result
        scores = (result["relevance"]["score"], result["novelty"]["score"],
                  result["borrowing"]["percent"])
        if animate:
            self.score_board.animate_scores(*scores)
        else:
            self.score_board.set_scores(*scores)
        self.details_view.setHtml(self._details_html(result))
        return result

    @staticmethod
    def _details_html(result):
        def block(title, key, unit):
            data = result[key]
            value = data.get("score", data.get("percent"))
            items = "".join(f"<li>{d}</li>" for d in data["details"])
            return (f"<p><b>{title}: {value}{unit} — {data['label']}</b></p>"
                    f"<ul>{items}</ul>")
        return (block("Актуальность", "relevance", "/100")
                + block("Новизна", "novelty", "/100")
                + block("Заимствования", "borrowing", " %"))

    # ------------------------------------------------------------- report

    def download_report(self):
        suggested = (self.current_path.stem + "_оценка.md" if self.current_path
                     else "vak_article_оценка.md")
        path, _ = QFileDialog.getSaveFileName(
            self, "Скачать отчёт об оценке", suggested, DOC_FILTER)
        if not path:
            return None
        target = Path(path)
        if target.suffix.lower() not in (".md", ".txt"):
            target = target.with_suffix(".md")
        return self.write_report(target)

    def write_report(self, path):
        denied = self.role_profile.check("reports")
        if denied.reason:
            self.statusBar().showMessage(
                f"Отчёт не сохранён: {denied.reason}", 6000)
            return None
        result = self.last_result or self.refresh_metrics(animate=False)
        text = metrics.report_text(
            result, source=str(self.current_path or "несохранённая статья"),
            profile=self.current_profile())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.report_path_edit.setText(str(path))
        self.statusBar().showMessage(f"Отчёт сохранён: {path}", 8000)
        return path

    def open_report_file(self):
        path = self.report_path_edit.text()
        if path and Path(path).exists():
            import os
            os.startfile(path)

    def closeEvent(self, event):
        self.conn.close()
        super().closeEvent(event)


# Backwards/forwards compatible name for the panel design.
PhdBlenderWindow = MainWindow
