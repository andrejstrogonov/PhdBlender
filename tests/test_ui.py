import pytest

pytest.importorskip("PyQt6")

from conftest import REPO_ROOT
from PyQt6.QtWidgets import QTableWidget

from phdblender import roles, rules_db, ui

SAMPLE = """# СТАТЬЯ

## Введение
Актуальность связана с языковыми моделями и машинным обучением.

## Эксперимент
Предложена новая архитектура, получен результат 0,87 и 45 мутантов.

## Список литературы

1. Yu Y. Large Language Models // ACM. 2025. DOI: 10.1/1.
"""


@pytest.fixture()
def window(qapp, tmp_path):
    win = ui.MainWindow(db_path=tmp_path / "rules.db")
    win.role_combo.setCurrentIndex(1)  # аспирант — полный доступ
    yield win
    win.close()


def test_student_role_limits_ui(qapp, tmp_path):
    win = ui.MainWindow(db_path=tmp_path / "rules.db")
    try:
        visibility = {win.tabs.tabText(i): win.tabs.isTabVisible(i)
                      for i in range(win.tabs.count())}
        assert visibility["ИИ-генерация"] is False
        assert visibility["Регистрации и патенты"] is False
        assert visibility["Диссертация"] is False
        assert visibility["Форматирование DOCX"] is True
        assert win.role_profile.role is roles.Role.STUDENT
        assert win.role_profile.can("format_docx")
        assert win.format_panel.format_button.isEnabled()
        assert not win.role_profile.can("edit_rules")
        assert win.rules_table.editTriggers() == \
            QTableWidget.EditTrigger.NoEditTriggers
        assert win.download_button.isEnabled() is False
    finally:
        win.close()


def test_editor_and_gauges_exist(window):
    assert window.editor is not None
    for gauge in (window.score_board.relevance_gauge,
                  window.score_board.novelty_gauge,
                  window.score_board.borrowing_gauge):
        assert 0 <= gauge.value <= 100
    tabs = {window.tabs.tabText(i) for i in range(window.tabs.count())}
    assert {"Текст (.md / .txt)", "Рисунки", "Литература",
            "Правила (шаблон)"} <= tabs


def test_metrics_update_on_text(window):
    window.editor.setPlainText(SAMPLE)
    result = window.refresh_metrics(animate=False)
    board = window.score_board
    assert result["relevance"]["score"] == board.relevance_gauge.value
    assert result["novelty"]["score"] == board.novelty_gauge.value
    assert result["borrowing"]["percent"] == board.borrowing_gauge.value


def test_save_and_load_md_and_txt(window, tmp_path):
    window.editor.setPlainText(SAMPLE)
    md = tmp_path / "article.md"
    window._write_document(md)
    assert md.read_text(encoding="utf-8") == SAMPLE
    txt = tmp_path / "article.txt"
    window._write_document(txt)
    assert txt.exists()
    window.editor.clear()
    window.load_file(md)
    assert "СТАТЬЯ" in window.editor.toPlainText()


def test_append_figure(window, tmp_path):
    md = tmp_path / "article.md"
    md.write_text("# T\n\n## Список литературы\n\n1. А.\n", encoding="utf-8")
    window.load_file(md)
    image = REPO_ROOT / "data/papers/agent_ai_paper/figures/fig1_architecture.png"
    ref = window.insert_figure(image)
    assert ref == "figures/fig1_architecture.png"
    assert (tmp_path / "figures/fig1_architecture.png").exists()
    assert "![Рисунок 1](figures/fig1_architecture.png)" in window.editor.toPlainText()
    window.reload_figure_list()
    assert window.figures_list.count() == 1


def test_append_reference_renumbers(window):
    window.editor.setPlainText(
        "# T\n\n## Список литературы\n\n1. Первый.\n")
    number = window.append_reference("Второй источник.")
    assert number == 2
    assert "2. Второй источник." in window.editor.toPlainText()
    assert window.references_list.count() == 2


def test_append_reference_creates_section(window):
    window.editor.setPlainText("# T\n\nВведение без библиографии.\n")
    window.append_reference("Единственный источник.")
    assert "## Список литературы" in window.editor.toPlainText()
    assert "1. Единственный источник." in window.editor.toPlainText()


def test_rules_table_editable(window):
    assert window.rules_table.rowCount() > 0
    changed = False
    for i in range(window.rules_table.rowCount()):
        if window.rules_table.item(i, 1).text() == "margin_left_cm":
            window.rules_table.item(i, 2).setText("2.5")
            changed = True
            break
    assert changed
    window.save_rules_table()
    rules = rules_db.get_flat_rules(window.conn, window.current_profile())
    assert rules["margin_left_cm"] == "2.5"


def test_skeleton_from_template(window):
    window.editor.setPlainText("")
    text = window.skeleton_text()
    assert "УДК" in text
    assert "## Введение" in text


def test_convert_to_word(window, tmp_path):
    md = tmp_path / "article.md"
    md.write_text(SAMPLE, encoding="utf-8")
    window.load_file(md)
    out = window.convert_to_word()
    assert out is not None and out.exists()


def test_write_report_file(window, tmp_path):
    window.editor.setPlainText(SAMPLE)
    window.refresh_metrics(animate=False)
    report = tmp_path / "report.md"
    window.write_report(report)
    content = report.read_text(encoding="utf-8")
    assert "Актуальность" in content
    assert "Заимствования" in content
    assert window.report_path_edit.text() == str(report)


def test_cli_module_exposes_run():
    assert callable(ui.run)


def test_run_entrypoint_exists():
    from phdblender.ui import run  # noqa: F401
    from phdblender.ui.main_window import PhdBlenderWindow
    assert PhdBlenderWindow is ui.MainWindow


# ---------------------------------------------------------------- AI panel

def test_ai_panel_tab_exists(window):
    tabs = {window.tabs.tabText(i) for i in range(window.tabs.count())}
    assert "ИИ-генерация" in tabs
    assert window.ai_panel is not None
    from phdblender.ui.ai_panel import PRESET_REWRITE_DOCUMENT
    assert window.ai_panel.preset_combo.count() >= 5
    assert PRESET_REWRITE_DOCUMENT in [
        window.ai_panel.preset_combo.itemText(i)
        for i in range(window.ai_panel.preset_combo.count())]


def test_ai_panel_fields_have_defaults(window):
    panel = window.ai_panel
    assert panel.base_url_edit.text().strip()
    assert panel.model_edit.text().strip()
    assert panel.cache is not None


def test_show_ai_tab_selects_panel(window):
    window.show_ai_tab()
    assert window.tabs.currentWidget() is window.ai_panel


def test_ai_panel_client_talks_to_backend(window, monkeypatch):
    from phdblender import llm

    def fake_post_json(url, headers, payload, timeout):
        return {"choices": [{"message": {"content": "ИИ-ответ модели"}}]}

    monkeypatch.setattr(llm, "_post_json", fake_post_json)
    panel = window.ai_panel
    client = panel._make_client()
    answer = client.chat([{"role": "user", "content": "привет"}])
    assert answer == "ИИ-ответ модели"
    assert panel.cache.stats()["entries"] > 0


def test_ai_panel_document_rewrite_preserves_headings(window, monkeypatch):
    from phdblender.llm import rewrite_document

    def fake_post_json(url, headers, payload, timeout):
        return {"choices": [{"message": {"content": "ПЕРЕПИСАНО"}}]}

    monkeypatch.setattr("phdblender.llm._post_json", fake_post_json)
    window.editor.setPlainText(
        "# Заголовок\n\nДлинный абзац про машинное обучение и нейросети, "
        "который будет переписан.\n\n![Рисунок 1](fig.png)\n")
    client = window.ai_panel._make_client()
    rewritten = rewrite_document(client, window.editor.toPlainText())
    assert "# Заголовок" in rewritten
    assert "![Рисунок 1](fig.png)" in rewritten


# ----------------------------------------------------- IP docs & dissertation

def test_new_tabs_exist(window):
    tabs = {window.tabs.tabText(i) for i in range(window.tabs.count())}
    assert "Регистрации и патенты" in tabs
    assert "Диссертация" in tabs
    assert window.ip_panel is not None
    assert window.dissertation_panel is not None


def test_ip_panel_generates_requested_counts(window):
    panel = window.ip_panel
    panel.topic_edit.setText("Тестовая тема")
    panel.software_spin.setValue(2)
    panel.patent_spin.setValue(3)
    docs = panel.generate()
    assert len(docs) == 5
    assert panel.docs_list.count() == 5
    assert panel.preview.toPlainText().strip()


def test_ip_panel_inserts_into_editor(window):
    panel = window.ip_panel
    panel.topic_edit.setText("Тестовая тема")
    panel.software_spin.setValue(1)
    panel.patent_spin.setValue(1)
    window.editor.clear()
    panel.insert_into_editor()
    text = window.editor.toPlainText()
    assert "Программа для ЭВМ" in text
    assert "Формула изобретения" in text


def test_ip_panel_save_series(window, tmp_path):
    panel = window.ip_panel
    panel.software_spin.setValue(1)
    panel.patent_spin.setValue(0)
    panel.generate()
    paths = panel.save_series(tmp_path / "out")
    assert len(paths) == 1
    assert paths[0].exists()


def test_dissertation_panel_assembles_from_sources(window, tmp_path):
    panel = window.dissertation_panel
    src = tmp_path / "sources"
    src.mkdir()
    (src / "vak_article_1.md").write_text("# Статья 1\n\nТекст статьи.",
                                          encoding="utf-8")
    (src / "review_opponent_1.md").write_text("# Отзыв 1\n\nТекст отзыва.",
                                              encoding="utf-8")
    panel.dir_edit.setText(str(src))
    panel.reload_sources()
    for kind in ("article", "review"):
        check, spin, _found = panel.kind_rows[kind]
        check.setChecked(True)
        spin.setValue(1)
    for kind in ("patent", "software"):
        check, spin, _found = panel.kind_rows[kind]
        check.setChecked(False)
        spin.setValue(0)
    markdown = panel.assemble(reload_first=True)
    assert markdown is not None
    assert "## ГЛАВА 1. Статья 1" in markdown
    assert "ОТЗЫВ ОППОНЕНТА 1" in markdown
    assert panel.preview.toPlainText() == markdown


def test_dissertation_panel_blocks_when_sources_missing(window, tmp_path):
    panel = window.dissertation_panel
    src = tmp_path / "empty"
    src.mkdir()
    panel.dir_edit.setText(str(src))
    check, spin, _found = panel.kind_rows["article"]
    check.setChecked(True)
    spin.setValue(5)
    assert panel.assemble(reload_first=True) is None
    assert "доступно" in panel.status_label.text() or "отменена" in panel.status_label.text()


def test_dissertation_plan_from_panel(window):
    plan = window.dissertation_panel.current_plan()
    assert plan.include_articles
    assert plan.articles_count == 1
    assert not plan.include_reviews
    assert plan.reviews_count == 0


# ------------------------------------------------------------------ plugins

PLUGIN_FILE = """\
import PyQt6.QtWidgets as QtWidgets

PLUGIN_META = {"name": "Test Plugin", "version": "1.0",
               "description": "тест"}

def register(api):
    api.register_theme("Тест-тема", "QWidget {}")
    api.register_tab("Тест-вкладка", lambda window: QtWidgets.QWidget())
    api.register_tab("Правка правил", lambda window: QtWidgets.QWidget(),
                     required_feature="edit_rules")
    api.register_toolbar_action("Тест-кнопка", lambda window: None)
    api.register_text_transform("верх", str.upper)
"""

BROKEN_PLUGIN_FILE = "raise RuntimeError('бум')\n"


def test_main_window_loads_plugins(qapp, tmp_path):
    plugin = tmp_path / "test_plugin.py"
    plugin.write_text(PLUGIN_FILE, encoding="utf-8")
    win = ui.MainWindow(db_path=tmp_path / "rules.db", plugin_paths=[plugin])
    try:
        manager = win.plugin_manager
        assert manager.plugins[0].name == "Test Plugin"
        assert not manager.errors
        assert "Тест-тема" in manager.themes
        assert "верх" in manager.text_transforms
        tabs = {win.tabs.tabText(i) for i in range(win.tabs.count())}
        assert "Тест-вкладка" in tabs
        labels = [action.text() for action in win.toolbar.actions()]
        assert "Тест-кнопка" in labels
    finally:
        win.close()


def test_plugin_tab_respects_role(qapp, tmp_path):
    plugin = tmp_path / "test_plugin.py"
    plugin.write_text(PLUGIN_FILE, encoding="utf-8")
    win = ui.MainWindow(db_path=tmp_path / "rules.db", plugin_paths=[plugin])
    try:
        indexes = {win.tabs.tabText(i): i for i in range(win.tabs.count())}
        assert win.tabs.isTabVisible(indexes["Тест-вкладка"])
        assert not win.tabs.isTabVisible(indexes["Правка правил"])
        win.role_combo.setCurrentIndex(1)  # аспирант
        assert win.tabs.isTabVisible(indexes["Правка правил"])
    finally:
        win.close()


def test_main_window_tolerates_broken_plugin(qapp, tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text(BROKEN_PLUGIN_FILE, encoding="utf-8")
    good = tmp_path / "good.py"
    good.write_text(
        "def register(api):\n"
        "    api.register_theme('Хорошая', 'QWidget {}')\n",
        encoding="utf-8")
    win = ui.MainWindow(db_path=tmp_path / "rules.db",
                        plugin_paths=[broken, good])
    try:
        assert len(win.plugin_manager.errors) == 1
        assert "Хорошая" in win.plugin_manager.themes
        assert [info.name for info in win.plugin_manager.plugins] == ["good"]
        assert win.role_profile.role is roles.Role.STUDENT
    finally:
        win.close()


def test_dissertation_panel_init_package(window, tmp_path):
    panel = window.dissertation_panel
    src = tmp_path / "sources"
    src.mkdir()
    (src / "vak_article_1.md").write_text(
        "# Статья 1\n\nТекст статьи.\n", encoding="utf-8")
    (src / "review_opponent_1.md").write_text(
        "# Отзыв 1\n\nТекст отзыва.\n", encoding="utf-8")
    panel.dir_edit.setText(str(src))
    out = tmp_path / "package"
    result = panel.init_package(out)
    assert result is not None
    assert result.markdown_path is not None
    assert result.markdown_path.exists()
    assert (out / "articles" / "vak_article_1.md").exists()
    assert (out / "reviews" / "review_opponent_1.md").exists()
    assert (out / "dissertation.docx").exists()
    assert "Комплект" in panel.status_label.text()
    assert "articles" in panel.preview.toPlainText()
