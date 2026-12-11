"""Control flow inside Python functions: blocks, edges, dominators (schema 0.6)."""

from __future__ import annotations

import ast
import textwrap

from codegraph_extract_py.flow import build, records


def flow(src: str):
    fn = ast.parse(textwrap.dedent(src)).body[0]
    return build(fn)


def edges(f) -> set[tuple[str, str, str]]:
    return set(f.edges)


def test_straight_line_is_one_block_on_every_path():
    f, p = flow(
        """
        def f(x):
            y = x + 1
            g(y)
            return y
        """
    )
    assert list(f.blocks) == ["entry", "exit", "body.0"]
    assert f.blocks["body.0"].stmts == 3
    assert edges(f) == {("entry", "body.0", "fall"), ("body.0", "exit", "return")}
    assert p["body.0"]["every_path"] and p["body.0"]["idom"] == "entry"


def test_if_else_branches_and_joins():
    f, p = flow(
        """
        def f(c):
            x = 1
            if c:
                a()
            else:
                b()
            return x
        """
    )
    # the test ends the block that holds `x = 1`
    assert f.blocks["body.0"].end == 4  # line 1 is blank: x = 1 on 3, the test on 4
    assert ("body.0", "body.1.body.0", "true") in edges(f)
    assert ("body.0", "body.1.orelse.0", "false") in edges(f)
    assert {("body.1.body.0", "body.2", "fall"), ("body.1.orelse.0", "body.2", "fall")} <= edges(f)
    assert p["body.2"]["every_path"] and p["body.2"]["idom"] == "body.0"
    assert not p["body.1.body.0"]["every_path"]
    # always before / always after: dominators and post-dominators
    assert p["body.2"]["doms"] == ["body.0", "entry"]
    assert p["body.1.body.0"]["pdoms"] == ["body.2", "exit"]
    assert "body.1.body.0" not in p["body.2"]["doms"]  # a() is not always before the return


def test_guard_with_return_or_raise():
    _, p = flow(
        """
        def f(x):
            if not x:
                return None
            work(x)
        """
    )
    assert not p["body.1"]["every_path"]  # the early return skips it
    assert p["body.1"]["every_valid_path"]  # but it is an argument check: a guard

    _, p = flow(
        """
        def f(x):
            if not x:
                raise ValueError(x)
            work(x)
        """
    )
    assert p["body.1"]["every_path"]  # raising paths do not count ...
    assert not p["body.1"]["every_exit"]  # ... except for every_exit


def test_while_with_break_and_continue():
    f, _ = flow(
        """
        def f(items):
            while items:
                x = items.pop()
                if x is None:
                    continue
                if x == 0:
                    break
                use(x)
            done()
        """
    )
    assert f.blocks["body.0"].kind == "loop"
    e = edges(f)
    assert ("body.0", "body.0.body.0", "true") in e
    assert ("body.0.body.1.body.0", "body.0", "continue") in e
    assert ("body.0.body.2.body.0", "body.1", "break") in e
    assert ("body.0.body.2'", "body.0", "back") in e or any(
        k == "back" and b == "body.0" for _a, b, k in e
    )
    assert ("body.0", "body.1", "false") in e


def test_endless_loop_without_break_never_reaches_exit():
    _, p = flow(
        """
        def f():
            while True:
                tick()
        """
    )
    assert not any(v["every_path"] for v in p.values())
    assert not p["exit"]["reachable"]


def test_for_loop_kinds():
    f, _ = flow(
        """
        def f(xs):
            for x in xs:
                use(x)
            return 1
        """
    )
    e = edges(f)
    assert ("body.0", "body.0.body.0", "loop") in e
    assert ("body.0.body.0", "body.0", "back") in e
    assert ("body.0", "body.1", "done") in e


def test_try_except_edges_go_to_the_handler():
    f, p = flow(
        """
        def f(path):
            try:
                data = load(path)
                check(data)
            except OSError:
                data = None
            save(data)
        """
    )
    assert f.blocks["body.0.handlers.0"].kind == "handler"
    e = edges(f)
    assert ("body.0.body.0", "body.0.handlers.0", "except") in e
    assert ("body.0.handlers.0", "body.0.handlers.0.body.0", "fall") in e
    assert p["body.1"]["every_path"]  # save() runs either way


def test_match_without_wildcard_can_fall_through():
    f, _ = flow(
        """
        def f(cmd):
            match cmd:
                case "a":
                    a()
                case "b":
                    b()
            end()
        """
    )
    e = edges(f)
    assert ("body.0", "body.0.cases.0.body.0", "case") in e
    assert ("body.0", "body.1", "nomatch") in e


def test_keys_survive_an_edit_further_down():
    src = "def f(c):\n    if c:\n        a()\n    b()\n"
    before = set(build(ast.parse(src).body[0])[0].blocks)
    after = set(build(ast.parse(src + "    z()\n").body[0])[0].blocks)
    assert before <= after


def test_records_carry_ids_with_the_function():
    fn = ast.parse("def f():\n    return 1\n").body[0]
    recs = records("m.f", fn)
    blocks = [r for r in recs if r["t"] == "pyblock"]
    assert {r["id"] for r in blocks} == {"m.f#entry", "m.f#exit", "m.f#body.0"}
    assert {(r["a"], r["b"], r["kind"]) for r in recs if r["t"] == "pyflow"} == {
        ("m.f#entry", "m.f#body.0", "fall"),
        ("m.f#body.0", "m.f#exit", "return"),
    }


def test_a_nested_def_block_starts_at_its_decorators():
    f, _ = flow(
        """
        def f():
            @wrap(
                1,
            )
            def g():
                pass
            return g
        """
    )
    assert f.blocks["body.0"].line == 3  # the decorator, not the def on line 6


def test_a_return_after_work_is_not_a_guard():
    f, p = flow(
        """
        def f(x):
            y = g()
            if not y:
                return None
            work(x)
        """
    )
    assert ("body.1.body.0", "exit", "return") in {(a, b, k) for a, b, k in f.edges}
    assert not p["body.2"]["every_valid_path"]  # y is not a parameter, and not at the top
