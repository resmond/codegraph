"""Markdown for a scan-sources record. The .md files are generated: never edit them."""

from __future__ import annotations

STATUS = {
    "chosen": "chosen",
    "declined": "declined",
    "unreviewed": "unreviewed",
}


def _cell(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, list):
        v = ", ".join(map(str, v))
    return str(v).replace("|", "\\|").replace("\n", " ").strip()


def _head(doc: dict, src: str) -> list[str]:
    out = [
        f"# {doc['title']}",
        "",
        f"<!-- Generated from {src} by `uv run cg-scan-sources render`. Do not edit. -->",
        "",
        f"**Version described:** {doc['version']}  ",
        f"**Checked against:** {doc['as_of']}  ",
    ]
    if doc.get("used_by"):
        out.append(f"**Run by:** {', '.join(f'`{u}`' for u in doc['used_by'])}  ")
    if doc.get("upstream"):
        out.append(
            "**Upstream:** " + "; ".join(f"[{u['name']}]({u['url']})" for u in doc["upstream"])
        )
    out.append("")
    if doc.get("summary"):
        out += [doc["summary"].strip(), ""]
    if doc.get("watch"):
        out += ["Set up or read in: " + ", ".join(f"`{w}`" for w in doc["watch"]), ""]
    return out


def render_config(doc: dict, src: str) -> str:
    out = _head(doc, src)
    counts: dict[str, int] = {}
    for g in doc["groups"]:
        for o in g["options"]:
            counts[o["status"]] = counts.get(o["status"], 0) + 1
    out += [
        "Status: **chosen** = set on purpose; **declined** = considered and left unset, with a "
        "reason; **unreviewed** = left unset and nobody has recorded looking at it.",
        "",
        "| Status | Options |",
        "|---|---|",
        *(f"| {s} | {counts.get(s, 0)} |" for s in STATUS),
        "",
    ]
    for g in doc["groups"]:
        out += [f"## {g['title']}", ""]
        if g.get("description"):
            out += [g["description"].strip(), ""]
        out += ["| Option | Status | Ours | Default | Meaning |", "|---|---|---|---|---|"]
        for o in g["options"]:
            name = f"`{o['name']}`" + (f" (`{o['c_name']}`)" if o.get("c_name") else "")
            if o.get("reach"):
                name += f" - {o['reach']}"
            ours = o.get("ours") or ""
            out.append(
                f"| {_cell(name)} | {o['status']} | {_cell(ours)} | "
                f"{_cell(o.get('default'))} | {_cell(o['meaning'])} |"
            )
        notes = [o for o in g["options"] if o.get("reason") or o.get("note")]
        if notes:
            out.append("")
            for o in notes:
                parts = []
                if o.get("reason"):
                    parts.append(f"why: {_cell(o['reason'])}")
                if o.get("note"):
                    parts.append(f"note: {_cell(o['note'])}")
                out.append(f"- `{o['name']}` - " + "; ".join(parts))
        out.append("")
    sk = doc.get("stream_keys")
    if sk:
        out += ["## Set per stream", ""]
        if sk.get("description"):
            out += [sk["description"].strip(), ""]
        out += ["The values each stream gives them: [streams/](streams/).", ""]
        out += ["| Profile key | Meaning | When not set |", "|---|---|---|"]
        for k in sk["keys"]:
            out.append(f"| `{k['key']}` | {_cell(k['meaning'])} | {_cell(k.get('default'))} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _value(v) -> str:
    if v is None:
        return ""
    if v == "":
        return "(empty)"
    if isinstance(v, list):
        return ", ".join(f"`{x}`" for x in v) if v else "(none)"
    return f"`{v}`"


def render_stream(doc: dict, src: str) -> str:
    from . import profile_comments, profile_value, tool_configs

    projects = doc["projects"]
    out = [
        f"# {doc['title']}",
        "",
        f"<!-- Generated from streams/{src} by `uv run cg-scan-sources render`. Do not edit. -->",
        "",
        f"**Stream:** `{doc['stream']}`  ",
        f"**Checked against:** {doc['as_of']}  ",
        "**Projects:** " + ", ".join(f"`{p}`" for p in projects),
        "",
    ]
    if doc.get("summary"):
        out += [doc["summary"].strip(), ""]
    out += [
        "Values come from the projects' profiles "
        "(`packages/schema/src/codegraph_schema/projects/`); what each key does, and what "
        "codegraph does the same for every stream, is on the tool pages. "
        "A project with no value for any key of a tool does not use that tool.",
        "",
    ]
    out += _builds(doc)
    for t in tool_configs():
        sk = t.get("stream_keys")
        if not sk:
            continue
        used = [
            p for p in projects if any(profile_value(p, k["key"]) is not None for k in sk["keys"])
        ]
        out += [
            f"## {t['tool']}",
            "",
            f"Tool page: [{t['tool']}.config.md](../{t['tool']}.config.md)",
            "",
        ]
        if not used:
            out += ["No project of this stream uses it.", ""]
            continue
        out += ["| Key | " + " | ".join(used) + " |", "|---|" + "---|" * len(used)]
        notes = []
        for k in sk["keys"]:
            cells = []
            for p in used:
                cells.append(_cell(_value(profile_value(p, k["key"]))))
                c = profile_comments(p).get(k["key"])
                if c:
                    notes.append(f"- {p} `{k['key']}`: {_cell(c)}")
            out.append(f"| `{k['key']}` | " + " | ".join(cells) + " |")
        out.append("")
        if notes:
            out += ["Notes from the profiles:", "", *notes, ""]
    return "\n".join(out).rstrip() + "\n"


def _builds(doc: dict) -> list[str]:
    """The stream's builds: what writes each compile database and what its configure decides."""
    if not doc.get("builds"):
        return []
    out = [
        "## Builds",
        "",
        "What writes each C and C++ project's compile database, and the configure options that "
        "decide which code is compiled, hence parsed. How codegraph reads a database: "
        "[compile-database.config.md](../compile-database.config.md).",
        "",
    ]
    for b in doc["builds"]:
        out += [
            f"### {b['project']}",
            "",
            f"**Written by:** {_cell(b['producer'])}  ",
            f"**Recipe:** {_cell(b['recipe'])}",
            "",
        ]
        if b.get("database"):
            out += [f"**Database:** {_cell(b['database'])}", ""]
        opts = b.get("options") or []
        if opts:
            out += ["| Option | Status | Ours | Meaning |", "|---|---|---|---|"]
            for o in opts:
                out.append(
                    f"| `{_cell(o['name'])}` | {o['status']} | {_cell(o.get('ours'))} | "
                    f"{_cell(o['meaning'])} |"
                )
            notes = [o for o in opts if o.get("reason") or o.get("note")]
            if notes:
                out.append("")
                for o in notes:
                    parts = [f"why: {_cell(o['reason'])}"] if o.get("reason") else []
                    parts += [f"note: {_cell(o['note'])}"] if o.get("note") else []
                    out.append(f"- `{o['name']}` - " + "; ".join(parts))
            out.append("")
    return out


def render_output(doc: dict, src: str) -> str:
    out = _head(doc, src)
    out += ["| Group | Offered | Consumed |", "|---|---|---|"]
    for g in doc["groups"]:
        n = len(g["elements"])
        c = sum(1 for e in g["elements"] if e["consumed"])
        out.append(f"| [{g['title']}](#{g['id']}) | {n} | {c} |")
    out.append("")
    for g in doc["groups"]:
        out += [f'<a id="{g["id"]}"></a>', "", f"## {g['title']}", ""]
        if g.get("description"):
            out += [g["description"].strip(), ""]
        if g.get("offered_by"):
            out += [f"Offered by: {g['offered_by']}", ""]
        has_val = any("value" in e for e in g["elements"])
        used = [e for e in g["elements"] if e["consumed"]]
        rest = [e for e in g["elements"] if not e["consumed"]]
        if used:
            out += [f"### Consumed ({len(used)})", ""]
            out += ["| Element | Meaning | Used for | Feeds | In |", "|---|---|---|---|---|"]
            for e in used:
                out.append(
                    f"| {_name(e, has_val)} | {_meaning(e)} | {_cell(e.get('use'))}"
                    f"{' (' + _cell(e['note']) + ')' if e.get('note') else ''} | "
                    f"{_cell(e.get('maps_to'))} | {_cell(e.get('consumed_in'))} |"
                )
            out.append("")
        if rest:
            out += [f"### Offered, not consumed ({len(rest)})", ""]
            cat = any("category" in e for e in rest)
            out += [
                "| Element |" + (" Category |" if cat else "") + " Meaning |",
                "|---|" + ("---|" if cat else "") + "---|",
            ]
            for e in rest:
                note = f" *{_cell(e['note'])}*" if e.get("note") else ""
                out.append(
                    f"| {_name(e, has_val)} |"
                    + (f" {_cell(e.get('category'))} |" if cat else "")
                    + f" {_meaning(e)}{note} |"
                )
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def _meaning(e: dict) -> str:
    """The documented meaning, with the declared structure after it where there is one."""
    doc = _cell(e.get("doc"))
    return f"{doc}<br>`{_cell(e['signature'])}`" if e.get("signature") else doc


def _name(e: dict, has_val: bool) -> str:
    s = f"`{e['name']}`"
    if has_val and "value" in e:
        s += f" ({e['value']})"
    return s


def render(doc: dict, src: str) -> str:
    return {"tool_config": render_config, "tool_output": render_output, "stream": render_stream}[
        doc["kind"]
    ](doc, src)
