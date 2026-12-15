"""cg-scan-sources: the records in scan-sources/.

cg-scan-sources render [--check]       write each record's .md (--check: fail if one is stale)
cg-scan-sources check                  records against the code and the project profiles
cg-scan-sources refresh-libclang HDR   rebuild the generated groups of libclang.output.yaml
                                       from the installed bindings and Index.h (path HDR)
cg-scan-sources refresh-ast RST        rebuild the generated groups of python-ast.output.yaml
                                       from the interpreter's ast module and ast.rst (path RST)
cg-scan-sources refresh-git ADOC       rebuild the commit placeholders of git.output.yaml from
                                       git's pretty-formats.adoc (path ADOC)
cg-scan-sources load [--dry-run]       write the lineage (lineage.md's content) to the graph:
                                       tools, their elements and options, the fact kinds they
                                       feed, the builds' options, and each :Run's links to them
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from . import RECORDS, check_all, load, record_files
from .render import render


def _md(path: Path) -> Path:
    return path.with_suffix(".md")


def cmd_render(check_only: bool) -> int:
    stale = []
    for p in record_files():
        text = render(load(p), p.name)
        if _md(p).exists() and _md(p).read_text() == text:
            continue
        stale.append(_md(p).name)
        if not check_only:
            _md(p).write_text(text)
    from .lineage import PAGE, render_page

    text = render_page()
    if not (PAGE.exists() and PAGE.read_text() == text):
        stale.append(PAGE.name)
        if not check_only:
            PAGE.write_text(text)
    if stale:
        print(("stale: " if check_only else "written: ") + ", ".join(stale))
    return 1 if (check_only and stale) else 0


def cmd_check() -> int:
    problems = check_all()
    for x in problems:
        print(x)
    print(f"{len(record_files())} records, {len(problems)} problems")
    return 1 if problems else 0


HEADER = """\
# libclang output: what libclang gives back, its documented meaning, and what codegraph uses.
# Schema: packages/scan-sources/linkml/scan_sources.yaml (ToolOutput). The .md is generated.
# Groups marked `generated: true` are rewritten by `uv run cg-scan-sources refresh-libclang
# Index.h`: edit only `use`, `maps_to` and `note` there. Docs are the first sentence of the
# upstream documentation (LLVM, Apache-2.0 WITH LLVM-exception).
"""


def cmd_refresh_libclang(header: Path) -> int:
    from .libclang import refresh

    p = RECORDS / "libclang.output.yaml"
    doc = refresh(load(p), header.read_text())
    p.write_text(HEADER + yaml.safe_dump(doc, sort_keys=False, width=100, allow_unicode=True))
    print(f"refreshed {p}")
    return cmd_render(False)


AST_HEADER = """\
# Python ast output: what ast.parse gives back, its documented meaning, and what codegraph uses.
# Schema: packages/scan-sources/linkml/scan_sources.yaml (ToolOutput). The .md is generated.
# Groups marked `generated: true` are rewritten by `uv run cg-scan-sources refresh-ast ast.rst`:
# edit only `use`, `maps_to`, `note` and `name_clash` there. Docs are the first sentence of the
# Python documentation, Doc/library/ast.rst (PSF licence); signatures are the classes' own
# grammar lines.
"""


def cmd_refresh_ast(rst: Path) -> int:
    from .pyast import refresh

    p = RECORDS / "python-ast.output.yaml"
    doc = refresh(load(p), rst.read_text())
    p.write_text(AST_HEADER + yaml.safe_dump(doc, sort_keys=False, width=100, allow_unicode=True))
    print(f"refreshed {p}")
    return cmd_render(False)


GIT_HEADER = """\
# git output: what the git commands the night run calls give back, their documented meaning, and
# what codegraph uses. Schema: packages/scan-sources/linkml/scan_sources.yaml (ToolOutput). The .md
# is generated. The group marked `generated: true` is rewritten by `uv run cg-scan-sources
# refresh-git pretty-formats.adoc`: edit only `use`, `maps_to`, `note` and `name_clash` there.
# Meanings are the first sentence of git's documentation (GPL-2.0), quoted with their source.
"""


def cmd_refresh_git(adoc: Path) -> int:
    from .gitlog import refresh

    p = RECORDS / "git.output.yaml"
    doc = refresh(load(p), adoc.read_text())
    p.write_text(GIT_HEADER + yaml.safe_dump(doc, sort_keys=False, width=100, allow_unicode=True))
    print(f"refreshed {p}")
    return cmd_render(False)


def cmd_load(argv_db: argparse.Namespace) -> int:
    import time

    from codegraph_store import settings
    from codegraph_store.lock import writer
    from neo4j import GraphDatabase

    from .lineage import model
    from .neo4j_io import write

    t = time.time()
    m = model()
    sizes = {k: len(m[k]) for k in ("tools", "elements", "options", "kinds", "builds", "feeds")}
    print("lineage: " + ", ".join(f"{v} {k}" for k, v in sizes.items()))
    print("uses: " + "; ".join(f"{p} {', '.join(ts)}" for p, ts in sorted(m["uses"].items())))
    if argv_db.dry_run:
        print("dry run: nothing written")
        return 0
    conn = settings.resolve(argv_db.uri, argv_db.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with writer(driver, conn.database, "cg-scan-sources load"):
            got = write(driver, conn.database, m)
    for k, v in got.items():
        print(f"  {k:<10} {v:>6,}")
    print(f"lineage written in {time.time() - t:.0f} s")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--check", action="store_true")
    sub.add_parser("check")
    f = sub.add_parser("refresh-libclang")
    f.add_argument("header", type=Path)
    t = sub.add_parser("refresh-ast")
    t.add_argument("rst", type=Path)
    g = sub.add_parser("refresh-git")
    g.add_argument("adoc", type=Path)
    ld = sub.add_parser("load")
    ld.add_argument(
        "--dry-run", action="store_true", help="read the records and print; write nothing"
    )
    from codegraph_store import settings

    settings.add_arguments(ld)
    a = ap.parse_args(argv)
    if a.cmd == "load":
        return cmd_load(a)
    if a.cmd == "render":
        return cmd_render(a.check)
    if a.cmd == "check":
        return cmd_check()
    if a.cmd == "refresh-git":
        return cmd_refresh_git(a.adoc)
    if a.cmd == "refresh-ast":
        return cmd_refresh_ast(a.rst)
    return cmd_refresh_libclang(a.header)


if __name__ == "__main__":
    sys.exit(main())
