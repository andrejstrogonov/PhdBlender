"""Панель «Диссертация»: сборка документа из исходников по категориям.

Категории исходников (статьи, патенты, регистрации программ, отзывы
оппонентов) отмечаются галочками; для каждой включённой категории число
единиц вводится с клавиатуры в соответствующее поле счётчика.
"""
from pathlib import Path

from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import dissertation
from ..md2docx import convert_markdown

MD_FILTER = "Markdown (*.md);;Текст (*.txt);;Все файлы (*)"

class DissertationPanel(QWidget):
    """Вкладка сборки диссертации из исходников."""

    def __init__(self, window=None, parent=None):
        super().__init__(parent)
        self.window = window
        self.sources = []
        self._build_ui()
        self.reload_sources()

    def _build_ui(self):
        root = QVBoxLayout(self)

        source_group = QGroupBox("Исходники (каталог с .md/.txt файлами)")
        source_layout = QVBoxLayout(source_group)
        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(str(Path.cwd() / "data" / "papers"))
        dir_row.addWidget(QLabel("Каталог:"))
        dir_row.addWidget(self.dir_edit, stretch=1)
        browse = QPushButton("Обзор…")
        browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(browse)
        reload_button = QPushButton("Перечитать")
        reload_button.clicked.connect(self.reload_sources)
        dir_row.addWidget(reload_button)
        source_layout.addLayout(dir_row)
        self.availability_label = QLabel("Исходники не загружены.")
        source_layout.addWidget(self.availability_label)
        root.addWidget(source_group)

        plan_group = QGroupBox("Состав диссертации (галочка — включить, "
                               "число вводится с клавиатуры)")
        plan_layout = QVBoxLayout(plan_group)
        self.kind_rows = {}
        for kind in dissertation.KIND_ORDER:
            row = QHBoxLayout()
            check = QCheckBox(dissertation.KIND_LABELS[kind])
            spin = QSpinBox()
            spin.setRange(0, 99)
            spin.setValue(1 if kind == dissertation.ARTICLE else 0)
            spin.setKeyboardTracking(True)
            spin.setToolTip("Сколько единиц включить (введите с клавиатуры)")
            row.addWidget(check)
            row.addWidget(QLabel("шт.:"))
            row.addWidget(spin)
            row.addStretch()
            found = QLabel("доступно: 0")
            row.addWidget(found)
            plan_layout.addLayout(row)
            check.setChecked(kind == dissertation.ARTICLE)
            check.toggled.connect(
                lambda on, sp=spin: sp.setValue(max(sp.value(), 1) if on else 0))
            self.kind_rows[kind] = (check, spin, found)
        root.addWidget(plan_group)

        info_row = QHBoxLayout()
        info_row.addWidget(QLabel("Название:"))
        self.title_edit = QLineEdit(
            "Диссертация на соискание учёной степени кандидата наук")
        info_row.addWidget(self.title_edit, stretch=2)
        info_row.addWidget(QLabel("Соискатель:"))
        self.author_edit = QLineEdit()
        self.author_edit.setPlaceholderText("Фамилия И. О.")
        info_row.addWidget(self.author_edit, stretch=1)
        info_row.addWidget(QLabel("Специальность:"))
        self.specialty_edit = QLineEdit()
        self.specialty_edit.setPlaceholderText("2.3.1 — …")
        info_row.addWidget(self.specialty_edit, stretch=1)
        root.addLayout(info_row)

        assemble_row = QHBoxLayout()
        self.assemble_button = QPushButton("Собрать диссертацию")
        self.assemble_button.clicked.connect(self.assemble)
        assemble_row.addWidget(self.assemble_button)
        self.save_button = QPushButton("Сохранить в .md…")
        self.save_button.clicked.connect(self.save_markdown)
        assemble_row.addWidget(self.save_button)
        self.word_button = QPushButton("Конвертировать в Word")
        self.word_button.clicked.connect(self.convert_to_word)
        assemble_row.addWidget(self.word_button)
        self.package_button = QPushButton("Собрать комплект…")
        self.package_button.clicked.connect(self.init_package_interactive)
        assemble_row.addWidget(self.package_button)
        self.status_label = QLabel("")
        assemble_row.addWidget(self.status_label, stretch=1)
        root.addLayout(assemble_row)

        root.addWidget(QLabel("Предпросмотр:"))
        self.preview = QTextBrowser()
        root.addWidget(self.preview, stretch=1)

    # ------------------------------------------------------------- sources

    def _browse_dir(self):
        start = self.dir_edit.text().strip() or str(Path.cwd())
        path = QFileDialog.getExistingDirectory(
            self, "Каталог исходников", start)
        if path:
            self.dir_edit.setText(path)
            self.reload_sources()

    def reload_sources(self):
        self.sources = dissertation.load_sources(self.dir_edit.text().strip())
        for kind in dissertation.KIND_ORDER:
            available = sum(1 for s in self.sources if s.kind == kind)
            _check, _spin, found = self.kind_rows[kind]
            found.setText(f"доступно: {available}")
        self.status_label.setText(f"Загружено исходников: {len(self.sources)}.")
        return self.sources

    def current_plan(self):
        """Собрать план по галочкам и счётчикам панели."""
        counts = {
            dissertation.ARTICLE: (False, 0),
            dissertation.PATENT: (False, 0),
            dissertation.SOFTWARE: (False, 0),
            dissertation.REVIEW: (False, 0),
        }
        for kind, (check, spin, _found) in self.kind_rows.items():
            counts[kind] = (check.isChecked(), spin.value())
        return dissertation.DissertationPlan(
            title=self.title_edit.text().strip(),
            author=self.author_edit.text().strip(),
            specialty=self.specialty_edit.text().strip(),
            include_articles=counts[dissertation.ARTICLE][0],
            articles_count=counts[dissertation.ARTICLE][1],
            include_patents=counts[dissertation.PATENT][0],
            patents_count=counts[dissertation.PATENT][1],
            include_software=counts[dissertation.SOFTWARE][0],
            software_count=counts[dissertation.SOFTWARE][1],
            include_reviews=counts[dissertation.REVIEW][0],
            reviews_count=counts[dissertation.REVIEW][1],
        )

    # ------------------------------------------------------------ assembly

    def assemble(self, reload_first=True):
        """Собрать документ; вернуть Markdown или None при ошибке."""
        if reload_first:
            self.reload_sources()
        plan = self.current_plan()
        check = dissertation.check_plan(plan, self.sources)
        if not check.ok:
            self.status_label.setText("Сборка отменена: "
                                      + "; ".join(check.errors) + ".")
            self.preview.setPlainText("")
            return None
        markdown = dissertation.assemble_dissertation(plan, self.sources)
        self.preview.setPlainText(markdown)
        self.status_label.setText(
            f"Диссертация собрана ({len(markdown.splitlines())} строк).")
        return markdown

    def save_markdown(self, path=None):
        markdown = self.assemble(reload_first=False)
        if markdown is None:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(
                self, "Сохранить диссертацию", "dissertation.md", MD_FILTER)
            if not path:
                return None
        path = Path(path)
        if path.suffix.lower() not in (".md", ".txt"):
            path = path.with_suffix(".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markdown, encoding="utf-8")
        self.status_label.setText(f"Сохранено: {path}")
        return path

    def convert_to_word(self):
        markdown = self.assemble(reload_first=False)
        if markdown is None:
            return None
        if self.window is None:
            self.status_label.setText(
                "Конвертация в Word недоступна: не открыта база правил.")
            return None
        out = Path.cwd() / "dissertation.docx"
        convert_markdown(markdown, out, self.window.conn,
                         profile=self.window.current_profile(),
                         number_sections=False)
        self.status_label.setText(f"Word-документ сохранён: {out}")
        return out

    # ------------------------------------------------------ полный комплект

    def init_package_interactive(self):
        start = str(Path.cwd())
        work_dir = QFileDialog.getExistingDirectory(
            self, "Рабочая директория комплекта (создайте при необходимости)",
            start)
        if not work_dir:
            return None
        return self.init_package(work_dir)

    def init_package(self, work_dir):
        """Разложить все файлы и документ в рабочую директорию комплекта."""
        self.reload_sources()
        if not self.sources:
            self.status_label.setText(
                "Комплект не собран: исходники не найдены в "
                f"{self.dir_edit.text().strip()}.")
            return None
        result = dissertation.init_working_dir(
            work_dir, self.sources, plan=self.current_plan())
        if result.markdown_path is not None and self.window is not None:
            try:
                docx_path = result.work_dir / "dissertation.docx"
                convert_markdown(
                    result.markdown_path.read_text(encoding="utf-8"),
                    docx_path, self.window.conn,
                    profile=self.window.current_profile(),
                    number_sections=False)
                result.docx_path = docx_path
            except (OSError, ValueError, KeyError) as exc:
                result.errors.append(f"Word не создан: {exc}")
        self.status_label.setText(result.summary()
                                  + ("; ошибки: " + "; ".join(result.errors)
                                     if result.errors else ""))
        listing = ["Рабочая директория комплекта:"]
        for path in sorted(result.work_dir.rglob("*")):
            if path.is_file():
                listing.append(f"  {path.relative_to(result.work_dir)}")
        self.preview.setPlainText("\n".join(listing))
        return result
