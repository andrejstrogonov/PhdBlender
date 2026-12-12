"""Сборка диссертации из исходников.

Исходники делятся на четыре категории: статьи, патенты, регистрации
программ для ЭВМ и отзывы оппонентов. Для каждой категории отдельно
задаётся, включать ли её и сколько единиц взять, после чего модуль
собирает единый Markdown-документ диссертации: титульная часть,
оглавление, введение, главы и приложения, заключение.

Дополнительно модуль умеет инициализировать рабочую директорию
комплекта: раскладывает все исходные файлы по каталогам категорий и
сохраняет собранную диссертацию, чтобы комплект был полным сразу.
"""
import shutil
from dataclasses import dataclass, field
from pathlib import Path

ARTICLE = "article"
PATENT = "patent"
SOFTWARE = "software"
REVIEW = "review"

KIND_ORDER = (ARTICLE, PATENT, SOFTWARE, REVIEW)

KIND_LABELS = {
    ARTICLE: "Статьи",
    PATENT: "Патенты",
    SOFTWARE: "Регистрации программ",
    REVIEW: "Отзывы оппонентов",
}

KIND_SECTIONS = {
    ARTICLE: ("ГЛАВА {n}. {title}", 2),
    PATENT: ("ПАТЕНТ {n}. {title}", 3),
    SOFTWARE: ("СВИДЕТЕЛЬСТВО О РЕГИСТРАЦИИ ПРОГРАММЫ ДЛЯ ЭВМ №{n}. {title}",
               3),
    REVIEW: ("ОТЗЫВ ОППОНЕНТА {n}. {title}", 3),
}

KIND_HEADERS = {
    ARTICLE: "",
    PATENT: "РЕЗУЛЬТАТЫ, ЗАЩИЩЁННЫЕ ПАТЕНТАМИ",
    SOFTWARE: "ЗАРЕГИСТРИРОВАННЫЕ ПРОГРАММЫ ДЛЯ ЭВМ",
    REVIEW: "ПРИЛОЖЕНИЕ. ОТЗЫВЫ ОППОНЕНТОВ",
}

_MATCHERS = (
    (PATENT, ("patent", "патент")),
    (REVIEW, ("review", "отзыв", "opponent", "оппонент")),
    (SOFTWARE, ("software", "regist", "прогр", "регистр", "эвм")),
    (ARTICLE, ("article", "стать", "vak", "вак")),
)

_SOURCE_SUFFIXES = (".md", ".txt")

# Каталоги категорий внутри рабочей директории комплекта.
KIND_DIRS = {
    ARTICLE: "articles",
    PATENT: "patents",
    SOFTWARE: "software",
    REVIEW: "reviews",
}

DEFAULT_MARKDOWN_NAME = "dissertation.md"


@dataclass(frozen=True)
class SourceDoc:
    """Один исходник, вошедший или претендующий на вхождение в диссертацию."""

    kind: str
    title: str
    text: str
    path: str | None = None


@dataclass(frozen=True)
class DissertationPlan:
    """Что и в каком количестве включать в диссертацию."""

    title: str = "Диссертация на соискание учёной степени кандидата наук"
    author: str = ""
    specialty: str = ""
    include_articles: bool = True
    articles_count: int = 0
    include_patents: bool = False
    patents_count: int = 0
    include_software: bool = False
    software_count: int = 0
    include_reviews: bool = False
    reviews_count: int = 0

    def selected_counts(self):
        """Только включённые категории: {kind: количество}."""
        return {
            ARTICLE: self.articles_count if self.include_articles else 0,
            PATENT: self.patents_count if self.include_patents else 0,
            SOFTWARE: self.software_count if self.include_software else 0,
            REVIEW: self.reviews_count if self.include_reviews else 0,
        }


@dataclass
class PlanCheck:
    """Результат проверки плана по загруженным исходникам."""

    errors: list[str] = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


def classify_path(path):
    """Определить категорию исходника по имени файла.

    Нераспознанные имена по умолчанию считаются статьями — это самый
    частый вид исходников диссертации.
    """
    stem = Path(path).stem.lower()
    for kind, needles in _MATCHERS:
        if any(needle in stem for needle in needles):
            return kind
    return ARTICLE


def _first_heading(text, fallback):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or fallback
    return fallback


def load_sources(root):
    """Прочитать все .md/.txt в каталоге и разложить по категориям."""
    root = Path(root)
    sources = []
    if not root.is_dir():
        return sources
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _SOURCE_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if not text.strip():
            continue
        kind = classify_path(path)
        sources.append(SourceDoc(
            kind=kind,
            title=_first_heading(text, path.stem),
            text=text,
            path=str(path),
        ))
    return sources


def check_plan(plan, sources):
    """Хватает ли исходников по каждой включённой категории."""
    errors = []
    if not any(plan.selected_counts().values()):
        errors.append("не включён ни один раздел или количество равно нулю")
    for kind, count in plan.selected_counts().items():
        if count < 0:
            errors.append(f"{KIND_LABELS[kind]}: количество не может "
                          f"быть отрицательным")
        available = sum(1 for source in sources if source.kind == kind)
        if count > available:
            errors.append(f"{KIND_LABELS[kind]}: запрошено {count}, "
                          f"доступно {available}")
    return PlanCheck(errors=errors)


def select_sources(plan, sources):
    """Взять первые N исходников каждой включённой категории."""
    selected = {}
    for kind, count in plan.selected_counts().items():
        pool = [s for s in sources if s.kind == kind]
        selected[kind] = pool[:count] if count > 0 else []
    return selected


def _add_block(lines, source, caption, level):
    lines.append("")
    lines.append(f"{'#' * level} {caption}")
    lines.append("")
    lines.append(source.text.strip())
    lines.append("")


def assemble_dissertation(plan, sources):
    """Собрать Markdown-документ диссертации из плана и исходников."""
    selected = select_sources(plan, sources)
    check = check_plan(plan, sources)
    if not check.ok:
        raise ValueError("; ".join(check.errors))

    lines = [f"# {plan.title.strip() or 'Диссертация'}", ""]
    if plan.author.strip():
        lines += [f"**Соискатель:** {plan.author.strip()}", ""]
    if plan.specialty.strip():
        lines += [f"**Специальность:** {plan.specialty.strip()}", ""]
    lines += ["---", "", "## Оглавление", ""]

    for kind in KIND_ORDER:
        for position, source in enumerate(selected[kind], start=1):
            template, _level = KIND_SECTIONS[kind]
            lines.append("- " + template.format(n=position, title=source.title))
    if not any(selected.values()):
        lines.append("- (разделы не выбраны)")

    lines += ["", "---", "", "## ВВЕДЕНИЕ", "",
              ("Актуальность темы исследования определяется совокупностью "
               "результатов, полученных в подготовленных публикациях, "
               "патентах и зарегистрированных программах для ЭВМ."), ""]

    for kind in KIND_ORDER:
        chosen = selected[kind]
        if not chosen:
            continue
        template, level = KIND_SECTIONS[kind]
        if kind != ARTICLE:
            lines += ["---", "", f"## {KIND_HEADERS[kind]}", ""]
        for position, source in enumerate(chosen, start=1):
            caption = template.format(n=position, title=source.title)
            _add_block(lines, source, caption, level)

    lines += ["---", "", "## ЗАКЛЮЧЕНИЕ", "",
              ("Совокупность представленных результатов подтверждает "
               "достижение цели исследования."), "", "---", "",
              (f"*Документ собран автоматически модулем "
               f"phdblender.dissertation; категорий включено: "
               f"{sum(1 for items in selected.values() if items)}.*"), ""]
    return "\n".join(lines)


# ----------------------------------------------------- working dir package

@dataclass
class PackageInitResult:
    """Итог инициализации рабочей директории комплекта."""

    work_dir: Path
    copied: list[tuple[str, Path, Path]] = field(default_factory=list)
    markdown_path: Path | None = None
    docx_path: Path | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors

    def summary(self):
        counts = {kind: sum(1 for kind_, _src, _dest in self.copied
                            if kind_ == kind)
                  for kind in KIND_ORDER}
        parts = ", ".join(f"{KIND_LABELS[kind]}: {count}"
                          for kind, count in counts.items())
        text = f"Комплект: {self.work_dir} ({parts})"
        if self.markdown_path is not None:
            text += f"; документ: {self.markdown_path.name}"
        if self.docx_path is not None:
            text += f"; Word: {self.docx_path.name}"
        return text


def _unique_dest(dest_dir, name):
    """Путь без коллизий: к повторному имени добавляется счётчик."""
    candidate = dest_dir / name
    stem = Path(name).stem
    suffix = Path(name).suffix
    counter = 1
    while candidate.exists():
        candidate = dest_dir / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def init_working_dir(work_dir, sources, plan=None,
                     markdown_name=DEFAULT_MARKDOWN_NAME):
    """Инициализировать рабочую директорию комплекта диссертации.

    Создаёт каталоги категорий (articles, patents, software, reviews),
    копирует в них все исходные файлы и, если план собирается без ошибок,
    сохраняет собранную диссертацию в Markdown. Возвращает
    :class:`PackageInitResult` со списком скопированных файлов и ошибками.
    """
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    for kind in KIND_ORDER:
        (work_dir / KIND_DIRS[kind]).mkdir(exist_ok=True)

    result = PackageInitResult(work_dir=work_dir)
    for source in sources:
        if not source.path:
            result.errors.append(f"{source.title}: у исходника нет файла")
            continue
        src = Path(source.path)
        if not src.is_file():
            result.errors.append(f"{src.name}: файл не найден")
            continue
        dest_dir = work_dir / KIND_DIRS[source.kind]
        dest = _unique_dest(dest_dir, src.name)
        shutil.copy2(src, dest)
        result.copied.append((source.kind, src, dest))

    if plan is not None:
        check = check_plan(plan, sources)
        if check.ok:
            markdown = assemble_dissertation(plan, sources)
            md_path = work_dir / markdown_name
            md_path.write_text(markdown, encoding="utf-8")
            result.markdown_path = md_path
        else:
            result.errors.extend(check.errors)
    return result
