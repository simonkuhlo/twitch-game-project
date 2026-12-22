"""``tgame config export|import``: settings files from the command line.

The same export and import as the manager's Settings page (:mod:`tg_manager.config_transfer`),
without the preview in a form: ``--dry-run`` prints what would change instead. Saving uses the
same checks as the UI (the whole system is built from a copy of the config first).
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO, cast

from tg_manager.config_editor import (
    ConfigEditor,
    ConfigPath,
    ConfigSection,
    SaveRejectedError,
    SystemCheck,
)
from tg_manager.config_transfer import (
    ConfigTransfer,
    ExportContent,
    ImportMode,
    ImportRejectedError,
    SectionImport,
    parse,
)
from tg_manager.manager import manager_section
from tg_manager.system import build_system, config_sections
from tg_runtime import ConfigError, ConfigStore, FeatureDefinition, discover_features

EXIT_REJECTED = 2


def config_parser(config_option: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """The parser of ``tgame config``. ``config_option`` adds the shared ``--config``."""
    parser = argparse.ArgumentParser(
        prog="tgame config",
        description="Export and import settings files (like the manager's Settings page)",
    )
    actions = parser.add_subparsers(dest="action", required=True)

    export = actions.add_parser(
        "export", parents=[config_option], help="write a settings page (or all) to a file"
    )
    export.add_argument("section", nargs="?", help="e.g. obs or features/<name>")
    export.add_argument("--all", action="store_true", help="every settings page in one file")
    export.add_argument(
        "--full", action="store_true", help="all values, not only those that differ from defaults"
    )
    export.add_argument("-o", "--output", type=Path, help="file to write (default: print it)")

    imported = actions.add_parser(
        "import", parents=[config_option], help="merge an exported file into the settings"
    )
    imported.add_argument("file", type=Path)
    imported.add_argument(
        "--section", help="page to import into (default: the one the file was exported from)"
    )
    imported.add_argument("--mode", required=True, choices=["add", "override", "replace"])
    imported.add_argument(
        "--dry-run", action="store_true", help="only show what would change, write nothing"
    )
    return parser


def run_config(
    args: argparse.Namespace,
    *,
    environ: Mapping[str, str] | None = None,
    available: Mapping[str, FeatureDefinition[Any]] | None = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    """Run ``tgame config <action>``; returns the exit code."""
    config_dir = cast(Path, args.config)
    environ = os.environ if environ is None else environ
    available = discover_features() if available is None else available
    editor = ConfigEditor(ConfigStore(config_dir, environ=environ), environ)
    sections = {s.key: s for s in [*config_sections(available), manager_section()]}
    transfer = ConfigTransfer(editor)

    def check(copy: Path) -> None:
        build_system(copy, environ=environ, available=available)

    try:
        if args.action == "export":
            return _export(args, transfer, sections, out, err)
        return _import(args, editor, transfer, sections, check, out, err)
    except (SaveRejectedError, ConfigError) as error:
        print(error, file=err)
        for path, message in getattr(error, "errors", []):
            print(f"  - {_dotted(path) or '(section)'}: {message}", file=err)
        return EXIT_REJECTED


def _export(
    args: argparse.Namespace,
    transfer: ConfigTransfer,
    sections: Mapping[str, ConfigSection],
    out: TextIO,
    err: TextIO,
) -> int:
    content: ExportContent = "full" if args.full else "changes"
    if args.all == (args.section is not None):
        print("Name one settings page or pass --all.", file=err)
        return EXIT_REJECTED
    if args.all:
        text = transfer.export_all(list(sections.values()), content=content)
    else:
        section = sections.get(args.section)
        if section is None:
            print(_unknown(args.section, sections), file=err)
            return EXIT_REJECTED
        text = transfer.export(section, content=content)
    if args.output is None:
        out.write(text)
    else:
        cast(Path, args.output).write_text(text, encoding="utf-8")
        print(f"Wrote {args.output}", file=out)
    return 0


def _import(
    args: argparse.Namespace,
    editor: ConfigEditor,
    transfer: ConfigTransfer,
    sections: Mapping[str, ConfigSection],
    check: SystemCheck,
    out: TextIO,
    err: TextIO,
) -> int:
    path = cast(Path, args.file)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        print(f"Can't read {path}: {error}", file=err)
        return EXIT_REJECTED
    mode = cast(ImportMode, args.mode)
    key = cast(str | None, args.section)
    if key is None:
        header, _ = parse(text)
        if header is None:
            raise ImportRejectedError(f"{path} has no tgame_export table: pass --section")
        if "sections" in header:
            return _import_all(text, mode, transfer, sections, check, args.dry_run, out)
        key = str(header.get("section"))
    section = sections.get(key)
    if section is None:
        print(_unknown(key, sections), file=err)
        return EXIT_REJECTED
    result = transfer.import_section(section, text, mode)
    _report(result, out)
    if args.dry_run:
        return 0
    if not result.changed and not result.replace:
        return 0
    editor.save(
        section, result.value, version=result.view.version, check=check, replace=result.replace
    )
    print(f"Saved {result.view.file}. Restart the system to apply it.", file=out)
    return 0


def _import_all(
    text: str,
    mode: ImportMode,
    transfer: ConfigTransfer,
    sections: Mapping[str, ConfigSection],
    check: SystemCheck,
    dry_run: bool,
    out: TextIO,
) -> int:
    preview = transfer.import_all(sections, text, mode)
    for warning in preview.warnings:
        print(f"Warning: {warning}", file=out)
    for result in preview.sections:
        _report(result, out)
    if dry_run or not any(s.changed for s in preview.sections):
        return 0
    transfer.save_all(preview, {}, check)
    print("Saved. Restart the system to apply it.", file=out)
    return 0


def _report(result: SectionImport, out: TextIO) -> None:
    key = result.view.section.key
    for warning in result.warnings:
        print(f"Warning ({key}): {warning}", file=out)
    if result.changed:
        print(f"{key}: {', '.join(_dotted(p) for p in result.changed)}", file=out)
    else:
        print(f"{key}: no changes", file=out)


def _unknown(key: str, sections: Mapping[str, ConfigSection]) -> str:
    return f"There is no settings page {key!r}. Pages: {', '.join(sections)}"


def _dotted(path: ConfigPath | Sequence[object]) -> str:
    return ".".join(str(part) for part in path)
