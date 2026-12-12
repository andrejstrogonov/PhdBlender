"""Тесты инициализации рабочей директории комплекта диссертации."""
from phdblender.dissertation import (
    ARTICLE,
    KIND_DIRS,
    PATENT,
    REVIEW,
    SOFTWARE,
    DissertationPlan,
    SourceDoc,
    init_working_dir,
    load_sources,
)


def make_sources(tmp_path):
    src = tmp_path / "sources"
    src.mkdir()
    (src / "vak_article_1.md").write_text(
        "# Статья 1\n\nТекст статьи.\n", encoding="utf-8")
    (src / "patent_1.md").write_text("# Патент 1\n\nФормула.\n", encoding="utf-8")
    (src / "software_1.md").write_text(
        "# Программа 1\n\nАлгоритм.\n", encoding="utf-8")
    (src / "review_opponent_1.md").write_text(
        "# Отзыв 1\n\nТекст отзыва.\n", encoding="utf-8")
    return src


def make_plan():
    return DissertationPlan(
        author="Иванов И. И.", specialty="2.3.1",
        include_articles=True, articles_count=1,
        include_patents=True, patents_count=1,
        include_software=True, software_count=1,
        include_reviews=True, reviews_count=1,
    )


def test_init_working_dir_copies_files_by_categories(tmp_path):
    sources = load_sources(make_sources(tmp_path))
    result = init_working_dir(tmp_path / "package", sources)
    assert result.ok
    for kind in (ARTICLE, PATENT, SOFTWARE, REVIEW):
        category_dir = tmp_path / "package" / KIND_DIRS[kind]
        assert category_dir.is_dir()
        assert any(category_dir.iterdir())
    article = next(s for s in sources if s.kind == ARTICLE)
    copied = [dest for kind, _src, dest in result.copied if kind == ARTICLE]
    assert (tmp_path / "package" / KIND_DIRS[ARTICLE]
            / "vak_article_1.md") in copied
    assert article.text


def test_init_working_dir_writes_dissertation_markdown(tmp_path):
    sources = load_sources(make_sources(tmp_path))
    result = init_working_dir(tmp_path / "package", sources, plan=make_plan())
    assert result.markdown_path is not None
    assert result.markdown_path.name == "dissertation.md"
    markdown = result.markdown_path.read_text(encoding="utf-8")
    assert "# Диссертация" in markdown
    assert "Иванов И. И." in markdown
    assert "## ГЛАВА 1. Статья 1" in markdown


def test_init_working_dir_without_plan_skips_markdown(tmp_path):
    sources = load_sources(make_sources(tmp_path))
    result = init_working_dir(tmp_path / "package", sources)
    assert result.markdown_path is None
    assert not (tmp_path / "package" / "dissertation.md").exists()


def test_init_working_dir_reports_missing_files(tmp_path):
    sources = [
        SourceDoc(ARTICLE, "Статья", "Текст", str(tmp_path / "none.md")),
        SourceDoc(REVIEW, "Отзыв", "Текст", str(tmp_path / "existing.md")),
    ]
    (tmp_path / "existing.md").write_text("# Отзыв\n", encoding="utf-8")
    result = init_working_dir(tmp_path / "package", sources)
    assert not result.ok
    assert any("none.md" in error for error in result.errors)
    copied_names = [dest.name for _k, _s, dest in result.copied]
    assert "existing.md" in copied_names


def test_init_working_dir_deduplicates_same_names(tmp_path):
    first = tmp_path / "a"
    second = tmp_path / "b"
    first.mkdir()
    second.mkdir()
    (first / "article.md").write_text("# Первая\n", encoding="utf-8")
    (second / "article.md").write_text("# Вторая\n", encoding="utf-8")
    sources = load_sources(first) + load_sources(second)
    result = init_working_dir(tmp_path / "package", sources)
    names = sorted(dest.name for _k, _s, dest in result.copied)
    assert names == ["article.md", "article_1.md"]


def test_init_working_dir_is_rerunnable(tmp_path):
    sources = load_sources(make_sources(tmp_path))
    first = init_working_dir(tmp_path / "package", sources)
    second = init_working_dir(tmp_path / "package", sources)
    assert first.ok and second.ok
    names = [dest.name for _k, _s, dest in second.copied]
    assert len(names) == len(set(names))


def test_summary_mentions_categories_and_document(tmp_path):
    sources = load_sources(make_sources(tmp_path))
    result = init_working_dir(tmp_path / "package", sources, plan=make_plan())
    text = result.summary()
    assert "Статьи: 1" in text
    assert "dissertation.md" in text


def test_source_without_file_path_is_reported(tmp_path):
    sources = [SourceDoc(PATENT, "Патент без файла", "Текст", None)]
    result = init_working_dir(tmp_path / "package", sources)
    assert not result.ok
    assert result.copied == []
    assert any("нет файла" in error for error in result.errors)


def test_software_kind_constant_exists():
    assert KIND_DIRS[SOFTWARE] == "software"
