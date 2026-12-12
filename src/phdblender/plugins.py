"""Система плагинов PhdBlender.

Плагины позволяют студенту и аспиранту расширять программу своими
функциями: новые вкладки UI, кнопки панели инструментов, собственные
оформления (QSS-темы) и преобразования текста статьи.

Плагин — это .py файл (или пакет с __init__.py) в каталоге `plugins/`
рядом с запуском, в каталоге из переменной окружения PHDBLENDER_PLUGINS
либо в ~/.phdblender/plugins. Модуль определяет:

    PLUGIN_META = {"name": "…", "version": "1.0", "description": "…"}

    def register(api):
        api.register_tab("Моя вкладка", factory, required_feature=None)
        api.register_toolbar_action("Кнопка", callback)
        api.register_theme("Сепия", "QWidget { background: #fdf6e3; }")
        api.register_text_transform("Верхний регистр", func.upper)

`required_feature` привязывает вкладку к праву роли ("edit_rules",
"ai_generation", …): студенты увидят её, только если право есть в
базовом наборе. Сломанный плагин не влияет на программу — ошибка
попадает в список `PluginManager.errors`.
"""
import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

DEFAULT_PLUGIN_DIRNAME = "plugins"
ENV_PLUGIN_DIRS = "PHDBLENDER_PLUGINS"
USER_PLUGIN_DIR = Path.home() / ".phdblender" / "plugins"


def default_plugin_dirs():
    """Каталоги, в которых система ищет плагины."""
    dirs = [Path.cwd() / DEFAULT_PLUGIN_DIRNAME]
    env_value = os.environ.get(ENV_PLUGIN_DIRS, "")
    for part in env_value.split(os.pathsep):
        if part.strip():
            dirs.append(Path(part.strip()))
    dirs.append(USER_PLUGIN_DIR)
    unique = []
    seen = set()
    for path in dirs:
        resolved = str(path.resolve())
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    return unique


@dataclass(frozen=True)
class TabRegistration:
    """Вкладка UI, добавленная плагином."""

    plugin: str
    title: str
    factory: object
    required_feature: str | None = None


@dataclass(frozen=True)
class ToolbarActionRegistration:
    """Кнопка панели инструментов, добавленная плагином."""

    plugin: str
    label: str
    callback: object


@dataclass(frozen=True)
class TextTransformRegistration:
    """Преобразование текста статьи, добавленное плагином."""

    plugin: str
    name: str
    function: object


@dataclass
class PluginInfo:
    """Сведения о загруженном плагине."""

    name: str
    version: str
    description: str
    module: ModuleType | None = None
    path: str = ""


@dataclass
class PluginLoadError:
    """Ошибка загрузки одного плагина."""

    path: str
    message: str


class PluginAPI:
    """Объект, передаваемый в `register()` плагина."""

    def __init__(self, manager, plugin_name):
        self._manager = manager
        self._plugin_name = plugin_name

    def register_tab(self, title, factory, required_feature=None):
        """Добавить вкладку: factory(window) -> QWidget.

        `required_feature` — право роли ("edit_rules", …), при котором
        вкладка видима; None — видима всем ролям.
        """
        self._manager.tab_registrations.append(
            TabRegistration(self._plugin_name, title, factory,
                            required_feature))

    def register_toolbar_action(self, label, callback):
        """Добавить кнопку панели инструментов: callback(window)."""
        self._manager.action_registrations.append(
            ToolbarActionRegistration(self._plugin_name, label, callback))

    def register_theme(self, name, stylesheet):
        """Добавить оформление UI (QSS-таблица стилей)."""
        self._manager.themes[name] = stylesheet

    def register_text_transform(self, name, function):
        """Добавить преобразование текста статьи: str -> str."""
        self._manager.text_transforms[name] = function


class PluginManager:
    """Поиск, загрузка плагинов и хранилище их регистраций."""

    def __init__(self, search_paths=None):
        self.search_paths = list(search_paths) if search_paths is not None \
            else default_plugin_dirs()
        self.plugins: list[PluginInfo] = []
        self.errors: list[PluginLoadError] = []
        self.tab_registrations: list[TabRegistration] = []
        self.action_registrations: list[ToolbarActionRegistration] = []
        self.themes: dict[str, str] = {}
        self.text_transforms: dict[str, object] = {}

    def discover_modules(self):
        """Все файлы плагинов (.py и пакеты) из каталогов поиска."""
        found = []
        for search_path in self.search_paths:
            search_path = Path(search_path)
            if search_path.is_file() and search_path.suffix == ".py":
                found.append(search_path)
                continue
            if not search_path.is_dir():
                continue
            for path in sorted(search_path.iterdir()):
                if path.name.startswith("_"):
                    continue
                if path.is_file() and path.suffix == ".py" or (path / "__init__.py").is_file():
                    found.append(path)
        return found

    def load_all(self):
        """Загрузить все найденные плагины; ошибки не прерывают цикл."""
        for path in self.discover_modules():
            self.load_module(path)
        return self

    def load_module(self, path):
        """Загрузить один плагин по пути файла или пакета."""
        path = Path(path)
        module_name = f"phdblender_plugin_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"не удалось прочитать {path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            meta = dict(getattr(module, "PLUGIN_META", {}))
            info = PluginInfo(
                name=str(meta.get("name", path.stem)),
                version=str(meta.get("version", "0.0")),
                description=str(meta.get("description", "")),
                module=module,
                path=str(path),
            )
            register = getattr(module, "register", None)
            if callable(register):
                register(PluginAPI(self, info.name))
            self.plugins.append(info)
            return info
        except Exception as exc:  # noqa: BLE001 — плагин не должен ронять ПО
            self.errors.append(PluginLoadError(str(path), str(exc)))
            return None
