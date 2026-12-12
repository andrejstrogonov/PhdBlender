"""Command line interface of PhdBlender.

Commands:
    init-db                 create/fill the SQLite rule base
    show                    print rules, styles and sections of a profile
    generate                generate an article skeleton in Markdown
    convert                 convert article Markdown or txt to Word (.docx)
    dissertation-package    initialize a working directory and copy all
                            dissertation sources into a complete package
    ai                      talk to any OpenAI-compatible model backend
                            (models in Docker / any OpenAI API): rewrite or
                            generate documents quickly; responses are cached
                            in a document store (MongoDB or local JSON)
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import rules_db
from .dissertation import (
    ARTICLE,
    KIND_ORDER,
    PATENT,
    REVIEW,
    SOFTWARE,
    DissertationPlan,
    init_working_dir,
    load_sources,
)
from .docstore import get_cache
from .generator import generate_skeleton
from .gost_rules import GOST_PROFILE_NAMES
from .llm import LLMClient, rewrite_document, settings_from_env
from .md2docx import convert_markdown
from .package_builder import build_package
from .seed_data import PROFILES

DEFAULT_DB = os.environ.get("PHDBLENDER_DB", "data/vak_rules.db")


def _open_db(args):
    db_path = getattr(args, "db", None) or DEFAULT_DB
    existed = Path(db_path).exists()
    conn = rules_db.init_db(db_path)
    if not existed:
        print(f"Rule base created: {db_path}")
    return conn


def cmd_init_db(args):
    conn = rules_db.init_db(args.db, force=args.force)
    for profile in rules_db.profiles(conn):
        n_rules = len(rules_db.get_flat_rules(conn, profile))
        n_styles = len(rules_db.get_styles(conn, profile))
        n_sections = len(rules_db.get_sections(conn, profile))
        print(f"  {profile}: {n_rules} rules, {n_styles} styles, {n_sections} sections")
    conn.close()
    return 0


def cmd_show(args):
    conn = _open_db(args)
    meta = rules_db.get_meta(conn, args.profile)
    for key, value in meta.items():
        print(f"{key}: {value}")
    print()
    for category, values in rules_db.get_rules(conn, args.profile).items():
        print(f"[{category}]")
        for name, value in values.items():
            print(f"  {name} = {value}")
    print()
    print("Styles:")
    for name in rules_db.get_styles(conn, args.profile):
        print(f"  {name}")
    conn.close()
    return 0


def cmd_generate(args):
    conn = _open_db(args)
    markdown = generate_skeleton(conn, profile=args.profile,
                                 author=args.author, title=args.title)
    conn.close()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown, encoding="utf-8")
    print(f"Skeleton written: {out} (profile: {args.profile})")
    return 0


SOURCE_SUFFIXES = (".md", ".txt")


def cmd_convert(args):
    conn = _open_db(args)
    md_path = Path(args.input)
    if md_path.suffix.lower() not in SOURCE_SUFFIXES:
        raise SystemExit(f"Unsupported input format: {md_path.suffix} (expected .md or .txt)")
    md_text = md_path.read_text(encoding="utf-8-sig")
    out = convert_markdown(
        md_text, args.out, conn, profile=args.profile,
        number_sections=not args.no_numbering, base_dir=md_path.parent)
    conn.close()
    print(f"Word document written: {out} (profile: {args.profile})")
    return 0


def cmd_ui(args):
    from .ui import run
    return run()


def cmd_package(args):
    outputs = build_package(
        args.manifest,
        args.out_dir,
        args.db,
        args.standard,
        neo4j_uri=args.neo4j_uri,
        mongo_uri=args.mongo_uri,
        upload=not args.offline,
    )
    for path in outputs:
        print(f"Word document written: {path}")
    print(f"Word package created: {Path(args.out_dir)}")
    return 0


def cmd_dissertation_package(args):
    sources = load_sources(args.sources)
    if not sources:
        print(f"No .md/.txt sources found in {args.sources}")
        return 1
    counts = {kind: sum(1 for s in sources if s.kind == kind)
              for kind in KIND_ORDER}
    plan = DissertationPlan(
        title=args.title,
        author=args.author,
        specialty=args.specialty,
        include_articles=counts[ARTICLE] > 0,
        articles_count=counts[ARTICLE],
        include_patents=counts[PATENT] > 0,
        patents_count=counts[PATENT],
        include_software=counts[SOFTWARE] > 0,
        software_count=counts[SOFTWARE],
        include_reviews=counts[REVIEW] > 0,
        reviews_count=counts[REVIEW],
    )
    result = init_working_dir(args.out, sources, plan=plan)
    print(result.summary())
    for kind, src, dest in result.copied:
        print(f"  {kind}: {src} -> {dest}")
    for error in result.errors:
        print(f"  error: {error}")
    return 0 if result.ok else 1


# ------------------------------------------------------------------- ai


def _ai_cache(args):
    """Cache backend for the ai subcommands (None when --no-cache)."""
    if args.no_cache:
        return None
    return get_cache(path=args.cache_file)


def _ai_client(args):
    settings = settings_from_env(
        base_url=args.base_url, model=args.model, api_key=args.api_key,
        temperature=args.temperature, max_tokens=args.max_tokens,
        timeout=args.timeout, cache_path=args.cache_file)
    return LLMClient(settings, cache=_ai_cache(args))


def cmd_ai_ping(args):
    client = _ai_client(args)
    print(json.dumps(client.settings.public_dict(), ensure_ascii=False, indent=2))
    if client.ping():
        print("Соединение с моделью: OK")
        return 0
    print("Соединение с моделью: недоступно (см. --base-url/--model и окружение)",
          file=sys.stderr)
    return 1


def cmd_ai_settings(args):
    client = _ai_client(args)
    print(json.dumps(client.settings.public_dict(), ensure_ascii=False, indent=2))
    if client.cache is not None:
        print("Кэш ответов:", json.dumps(client.cache.stats(), ensure_ascii=False))
    return 0


def cmd_ai_rewrite(args):
    source = Path(args.input)
    text = source.read_text(encoding="utf-8-sig")
    client = _ai_client(args)
    model = client.settings.model
    rewritten = rewrite_document(
        client, text, instruction=args.instruction, use_cache=not args.no_cache,
        max_chars_per_block=args.max_block_chars)
    target = Path(args.out) if args.out else source.with_name(
        source.stem + "_rewritten" + source.suffix)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rewritten, encoding="utf-8")
    print(f"Переписано моделью «{model}»: {source.name} -> {target}")
    print(f"  символов: {len(text)} -> {len(rewritten)}"
          f" (структура Markdown сохранена)")
    if client.cache is not None:
        print("Кэш ответов:", json.dumps(client.cache.stats(), ensure_ascii=False))
    return 0


def cmd_ai_generate(args):
    client = _ai_client(args)
    model = client.settings.model
    parts = [p.strip().lower() for p in args.parts.split(",") if p.strip()]
    lines = [f"# {args.topic}", ""]
    for part in parts:
        print(f"[ИИ] генерация раздела «{part}» моделью {model} …",
              file=sys.stderr)
        if part == "skeleton":
            body = client.generate_skeleton(args.topic, args.details,
                                            use_cache=not args.no_cache)
            lines += ["## Скелет статьи", "", body, ""]
        elif part in ("abstract", "аннотация"):
            body = client.generate_abstract(args.topic, args.topic,
                                            use_cache=not args.no_cache)
            lines += ["## Аннотация и ключевые слова", "", body, ""]
        elif part in ("introduction", "введение"):
            body = client.generate_section("Введение (актуальность, цель и задачи)",
                                           args.details,
                                           use_cache=not args.no_cache)
            lines += ["## Введение", "", body, ""]
        elif part in ("conclusion", "заключение"):
            body = client.generate_section("Заключение (результаты и выводы)",
                                           args.details,
                                           use_cache=not args.no_cache)
            lines += ["## Заключение", "", body, ""]
        else:
            body = client.generate_section(part.title(), args.details,
                                           use_cache=not args.no_cache)
            lines += [f"## {part.title()}", "", body, ""]
    out = "\n".join(lines).strip() + "\n"
    target = args.out
    if target:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(out, encoding="utf-8")
        print(f"Сгенерировано моделью «{model}» -> {target}")
    else:
        print(out)
    if client.cache is not None:
        print("Кэш ответов:", json.dumps(client.cache.stats(), ensure_ascii=False),
              file=sys.stderr)
    return 0


def cmd_ai_cache(args):
    cache = get_cache(path=args.cache_file)
    if args.clear:
        cache.clear()
        print("Кэш очищен.")
    print("Кэш ответов:", json.dumps(cache.stats(), ensure_ascii=False))
    return 0


def _add_ai_common(parser):
    parser.add_argument("--base-url", default=None,
                        help="OpenAI-совместимый endpoint, напр. "
                             "http://127.0.0.1:11434/v1 (Ollama в Docker)")
    parser.add_argument("--model", default=None,
                        help="имя модели, напр. llama3.2, gpt-4o-mini, qwen2.5:7b")
    parser.add_argument("--api-key", default=None,
                        help="ключ API (по умолчанию из OPENAI_API_KEY)")
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=None)
    parser.add_argument("--cache-file", default=None,
                        help="файл локального кэша (если не MongoDB)")
    parser.add_argument("--no-cache", action="store_true",
                        help="не использовать кэш ответов")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="phdblender",
        description="Генератор статей ВАК: правила в SQLite, конвертация в Word")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-db", help="создать/пересоздать базу правил")
    p_init.add_argument("--db", default=DEFAULT_DB)
    p_init.add_argument("--force", action="store_true",
                        help="пересоздать базу с нуля")
    p_init.set_defaults(func=cmd_init_db)

    p_show = sub.add_parser("show", help="показать правила профиля")
    p_show.add_argument("--db", default=DEFAULT_DB)
    p_show.add_argument("--profile", default="template",
                        choices=rules_db_seed_profiles())
    p_show.set_defaults(func=cmd_show)

    p_gen = sub.add_parser("generate", help="сгенерировать скелет статьи (Markdown)")
    p_gen.add_argument("--db", default=DEFAULT_DB)
    p_gen.add_argument("--profile", default="template",
                       choices=rules_db_seed_profiles())
    p_gen.add_argument("--author", default=None)
    p_gen.add_argument("--title", default=None)
    p_gen.add_argument("-o", "--out", default="vak_article_skeleton.md")
    p_gen.set_defaults(func=cmd_generate)

    p_conv = sub.add_parser("convert", help="сконвертировать Markdown или txt в Word")
    p_conv.add_argument("--db", default=DEFAULT_DB)
    p_conv.add_argument("--profile", default="template",
                        choices=rules_db_seed_profiles())
    p_conv.add_argument("input")
    p_conv.add_argument("-o", "--out", default=None)
    p_conv.add_argument("--no-numbering", action="store_true",
                        help="не нумеровать разделы")
    p_conv.set_defaults(func=cmd_convert)

    p_package = sub.add_parser(
        "build-package",
        help="загрузить сведения в Neo4j/MongoDB и создать комплект Word по ГОСТ",
    )
    p_package.add_argument("manifest", help="JSON-манифест с Markdown-текстами")
    p_package.add_argument("--db", default=DEFAULT_DB, help="SQLite-база правил")
    p_package.add_argument("--standard", choices=GOST_PROFILE_NAMES, default="gost-thesis")
    p_package.add_argument("--out-dir", default="output/dissertation_package")
    p_package.add_argument("--neo4j-uri", default=None)
    p_package.add_argument("--mongo-uri", default=None)
    p_package.add_argument(
        "--offline", action="store_true",
        help="не подключаться к Neo4j/MongoDB; только создать SQLite-правила и Word-файлы",
    )
    p_package.set_defaults(func=cmd_package)

    p_dpkg = sub.add_parser(
        "dissertation-package",
        help="инициализировать рабочую директорию и собрать комплект "
             "диссертации из каталога исходников",
    )
    p_dpkg.add_argument("sources", help="каталог с исходниками .md/.txt")
    p_dpkg.add_argument("--out", default="dissertation_package",
                        help="рабочая директория комплекта")
    p_dpkg.add_argument("--title",
                        default="Диссертация на соискание учёной степени "
                                "кандидата наук")
    p_dpkg.add_argument("--author", default="", help="Фамилия И. О.")
    p_dpkg.add_argument("--specialty", default="", help="2.3.1 — …")
    p_dpkg.set_defaults(func=cmd_dissertation_package)

    p_ui = sub.add_parser("ui", help="открыть редактор статьи с оценкой")
    p_ui.set_defaults(func=cmd_ui)

    p_ai = sub.add_parser(
        "ai",
        help="переписать/сгенерировать документы через OpenAI-совместимую модель",
    )
    ai_sub = p_ai.add_subparsers(dest="ai_command", required=True)

    p_ai_ping = ai_sub.add_parser("ping", help="проверить соединение с моделью")
    _add_ai_common(p_ai_ping)
    p_ai_ping.set_defaults(func=cmd_ai_ping)

    p_ai_settings = ai_sub.add_parser("settings", help="показать настройки модели")
    _add_ai_common(p_ai_settings)
    p_ai_settings.set_defaults(func=cmd_ai_settings)

    p_ai_rewrite = ai_sub.add_parser(
        "rewrite",
        help="переписать Markdown/текст в научном стиле (структура сохраняется)",
    )
    p_ai_rewrite.add_argument("input", help="файл .md/.txt для переписывания")
    p_ai_rewrite.add_argument("-o", "--out", default=None,
                              help="файл результата (по умолчанию <имя>_rewritten)")
    p_ai_rewrite.add_argument("--instruction", default=None,
                              help="дополнительная инструкция по стилю/правкам")
    p_ai_rewrite.add_argument("--max-block-chars", type=int, default=4000,
                              help="макс. длина абзаца на один запрос")
    _add_ai_common(p_ai_rewrite)
    p_ai_rewrite.set_defaults(func=cmd_ai_rewrite)

    p_ai_generate = ai_sub.add_parser(
        "generate",
        help="сгенерировать скелет/разделы статьи по теме",
    )
    p_ai_generate.add_argument("topic", help="тема статьи")
    p_ai_generate.add_argument("--parts", default="skeleton",
                               help="части через запятую: skeleton,abstract,"
                                    "introduction,conclusion или свои разделы")
    p_ai_generate.add_argument("--details", default="",
                               help="доп. сведения (объект, результаты, профиль)")
    p_ai_generate.add_argument("-o", "--out", default=None,
                               help="файл результата (по умолчанию stdout)")
    _add_ai_common(p_ai_generate)
    p_ai_generate.set_defaults(func=cmd_ai_generate)

    p_ai_cache = ai_sub.add_parser(
        "cache", help="показать/очистить кэш ответов модели")
    p_ai_cache.add_argument("--clear", action="store_true",
                            help="очистить кэш")
    p_ai_cache.add_argument("--cache-file", default=None)
    p_ai_cache.set_defaults(func=cmd_ai_cache)

    return parser


def rules_db_seed_profiles():
    return [*PROFILES, *GOST_PROFILE_NAMES]


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
