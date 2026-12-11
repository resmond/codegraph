"""C++ binding libraries and calls back into Python, from ``callarg`` records. Pure rules.

- Boost.Python: ``BOOST_PYTHON_MODULE(name)`` expands to ``init_module_<name>()``, whose body
  registers ``def("f", &fn)``, ``class_<T>("Name")`` with ``.def("m", &fn)`` and
  ``.add_property("p", &get, &set)``.
- pybind11: ``PYBIND11_MODULE(name, m)`` expands to ``pybind11_init_<name>(m)``, whose body
  registers ``m.def("f", &fn)`` (a lambda has no function to link: DECLARES only).
- Calls back into Python by name: in the files listed in boundaries.toml, a string given to
  ``forward*("straight_feed", ...)``, ``obj.attr("next_line")`` or ``hasattr(obj, "x")`` is a
  method the C++ expects on a Python object it was handed (``gcode.parse``'s canon object).
  The C++ function USES the endpoint (``role: calls``); Python methods of that name IMPLEMENT
  it, ``trust: pattern``, when there are few enough of them.
"""

from __future__ import annotations

import re

from .rules import Lift

_BOOST_MODULE = re.compile(r"@F@init_module_(\w+?)#")
_PYBIND_MODULE = re.compile(r"@F@pybind11_init_(\w+?)#")
MAX_CALLBACK_IMPLEMENTATIONS = 6


def _str(args: list, i: int) -> str | None:
    a = args[i] if len(args) > i else None
    return a.get("s") if a and "at" not in a else None


def _fns(args: list) -> list[str]:
    return [a["fn"] for a in args if a and "fn" in a]


def _bind(lift: Lift, c: dict, key: str, kind: str, boundary: str, fns: list[str], roles) -> None:
    ep = lift.endpoint("py", key, kind, boundary)
    site = c["site"].rsplit(":", 1)[0]
    lift.link(
        "DECLARES",
        "Symbol",
        c["src"],
        ep.uid,
        mechanism="binding-table",
        evidence=[site],
        trust="exact",
    )
    for fn, role in zip(fns, roles, strict=False):  # a property may have no setter
        lift.link(
            "IMPLEMENTS",
            "Symbol",
            fn,
            ep.uid,
            mechanism="binding-table",
            evidence=[site],
            trust="exact",
            role=role,
        )


def boost_python_modules(lift: Lift, callargs: list[dict], boundary: str) -> None:
    classes: dict[tuple[str, str], str] = {}  # (module, class_<T> usr prefix) -> Python name
    rows = []
    for c in callargs:
        m = _BOOST_MODULE.search(c["src"])
        if not m or "@N@boost@N@python@" not in c["callee"]:
            continue
        module = m.group(1)
        owner, _, method = c["callee"].partition("@F@")
        if "@S@class_>" in owner and method.startswith("class_#") and _str(c["args"], 0):
            classes[(module, owner)] = _str(c["args"], 0)
        rows.append((module, owner, method, c))
    for module, owner, method, c in rows:
        name = _str(c["args"], 0)
        if not name:
            continue
        lift.endpoint("py", module, "module", boundary)
        if owner.endswith("@N@boost@N@python") and method.startswith("def<"):
            _bind(lift, c, f"{module}.{name}", "function", boundary, _fns(c["args"])[:1], ["call"])
            lift.notes["boost_functions"] += 1
            continue
        cls = classes.get((module, owner))
        if cls is None:
            continue
        lift.endpoint("py", f"{module}.{cls}", "type", boundary)
        if method.startswith("def<"):
            _bind(
                lift, c, f"{module}.{cls}.{name}", "method", boundary, _fns(c["args"])[:1], ["call"]
            )
            lift.notes["boost_methods"] += 1
        elif method.startswith("add_property<"):
            _bind(
                lift,
                c,
                f"{module}.{cls}.{name}",
                "attribute",
                boundary,
                _fns(c["args"])[:2],
                ["get", "set"],
            )
            lift.notes["boost_properties"] += 1


def pybind11_modules(lift: Lift, callargs: list[dict], boundary: str) -> None:
    for c in callargs:
        m = _PYBIND_MODULE.search(c["src"])
        if not m or "@N@pybind11@S@module_@F@def<" not in c["callee"]:
            continue
        name = _str(c["args"], 0)
        if not name:
            continue
        module = m.group(1)
        lift.endpoint("py", module, "module", boundary)
        _bind(lift, c, f"{module}.{name}", "function", boundary, _fns(c["args"])[:1], ["call"])
        lift.notes["pybind11_functions"] += 1


_CALLBACK_CALLEES = ("@F@forward", "@F@attr#", "@F@hasattr#")


def python_callbacks(
    lift: Lift,
    callargs: list[dict],
    files: dict[str, str],
    py_methods: dict[str, list[str]],
    boundary: str,
) -> None:
    """``files``: C++ file -> the endpoint prefix of the object it calls back (``gcode.canon``)."""
    users: dict[tuple[str, str], list[str]] = {}
    for c in callargs:
        path = c["site"].rsplit(":", 2)[0]
        prefix = files.get(path)
        if prefix is None or not any(k in c["callee"] for k in _CALLBACK_CALLEES):
            continue
        if _PYBIND_MODULE.search(c["src"]):  # m.attr("MAX_ERROR") = ...: the module's own
            continue
        names = [a["s"] for a in c["args"] if a and "s" in a]
        if not names or not re.fullmatch(r"[A-Za-z_]\w*", names[0]) or names[0].startswith("__"):
            continue
        users.setdefault((c["src"], f"{prefix}.{names[0]}"), []).append(c["site"])
    done = set()
    for (src, key), sites in sorted(users.items()):
        ep = lift.endpoint("py-callback", key, "method", boundary)
        lift.link(
            "USES",
            "Symbol",
            src,
            ep.uid,
            role="calls",
            mechanism="callback",
            evidence=sites[:20],
            trust="exact",
            n=len(sites),
        )
        lift.notes["callback_uses"] += 1
        if ep.uid in done:
            continue
        done.add(ep.uid)
        impls = py_methods.get(key.rsplit(".", 1)[-1], [])
        if 0 < len(impls) <= MAX_CALLBACK_IMPLEMENTATIONS:
            for fid in impls:
                lift.link(
                    "IMPLEMENTS",
                    "PyFunc",
                    fid,
                    ep.uid,
                    mechanism="callback",
                    trust="pattern",
                    candidates=len(impls),
                )
            lift.notes["callback_implemented"] += 1
        elif impls:
            lift.notes["callback_too_many_implementations"] += 1
