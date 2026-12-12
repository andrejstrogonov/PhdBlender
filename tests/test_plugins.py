"""Тесты системы плагинов PhdBlender."""
from pathlib import Path

import pytest

from phdblender.plugins import (
    PluginAPI,
    PluginLoadError,
    PluginManager,
    default_plugin_dirs,
)

PLUGIN_SOURCE = '''\
PLUGIN_META = {"name": "Test Plugin", "version": "2.0",
               "description": "тестовый плагин"}
registered = None


def register(api):
    global registered
    registered = True
    api.register_theme("Тест-тема", "QWidget {}")
    api.register_tab("Тест-вкладка", lambda window: None)
    api.register_toolbar_action("Тест-кнопка", lambda window: None)
    api.register_text_transform("верх", str.upper)
    api.register_tab("Только аспирант", lambda window: None,
                     required_feature="edit_rules")
'''


def write_plugin(tmp_path, source, name="my_plugin.py"):
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_plugin_api_registers_everything():
    manager = PluginManager(search_paths=[])
    api = PluginAPI(manager, "inline")
    api.register_theme("Тема", "QWidget {}")
    api.register_tab("Вкладка", lambda window: None,
                     required_feature="edit_rules")
    api.register_toolbar_action("Кнопка", lambda window: None)
    api.register_text_transform("верх", str.upper)
    assert manager.themes["Тема"] == "QWidget {}"
    assert manager.tab_registrations[0].title == "Вкладка"
    assert manager.tab_registrations[0].required_feature == "edit_rules"
    assert manager.action_registrations[0].label == "Кнопка"
    assert manager.text_transforms["верх"] is str.upper


def test_load_all_from_directory(tmp_path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    write_plugin(plugin_dir, PLUGIN_SOURCE)
    manager = PluginManager(search_paths=[plugin_dir]).load_all()
    assert not manager.errors
    assert manager.plugins[0].name == "Test Plugin"
    assert manager.plugins[0].version == "2.0"
    assert "Тест-тема" in manager.themes
    assert len(manager.tab_registrations) == 2
    assert len(manager.action_registrations) == 1


def test_broken_plugin_is_reported_not_raised(tmp_path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    write_plugin(plugin_dir, "raise RuntimeError('бум')\n", "broken.py")
    write_plugin(plugin_dir, PLUGIN_SOURCE, "good.py")
    manager = PluginManager(search_paths=[plugin_dir]).load_all()
    assert len(manager.plugins) == 1
    assert len(manager.errors) == 1
    error = manager.errors[0]
    assert isinstance(error, PluginLoadError)
    assert "бум" in error.message


def test_syntax_error_plugin_is_reported(tmp_path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    write_plugin(plugin_dir, "def broken(:\n", "syntax.py")
    manager = PluginManager(search_paths=[plugin_dir]).load_all()
    assert manager.plugins == []
    assert len(manager.errors) == 1


def test_register_missing_is_tolerated(tmp_path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    write_plugin(plugin_dir, "PLUGIN_META = {'name': 'No register'}\n",
                 "passive.py")
    manager = PluginManager(search_paths=[plugin_dir]).load_all()
    assert manager.plugins[0].name == "No register"
    assert not manager.errors


def test_default_plugin_dirs_include_cwd_plugins():
    dirs = default_plugin_dirs()
    assert any(path.name == "plugins" for path in dirs)


def test_bundled_example_plugin_registers():
    pytest.importorskip("PyQt6")
    example = (Path(__file__).resolve().parent.parent / "plugins"
               / "example_theme.py")
    manager = PluginManager(search_paths=[example]).load_all()
    assert not manager.errors
    assert "Сепия" in manager.themes
    assert "верхний регистр" in manager.text_transforms
    assert any(t.title == "Статистика текста"
               for t in manager.tab_registrations)
