"""Boundary C rules: Boost.Python, pybind11 and calls back into Python by name."""

from __future__ import annotations

from codegraph_boundaries import cppbind, rules

B = "linuxcnc-python-c"
BOOST_INIT = "c:interpmodule.cc@F@init_module_interpreter#"
CLS = "c:@N@boost@N@python@S@class_>#$@S@Interp#$@N@boost@N@noncopyable_@S@noncopyable"
PYB_INIT = "c:gcodemodule.cc@F@pybind11_init_gcode#&$@N@pybind11@S@module_#"


def _ca(src, callee, args, line=1, path="src/emc/rs274ngc/interpmodule.cc"):
    return {"src": src, "callee": callee, "site": f"{path}:{line}:5", "args": args}


def test_boost_python_functions_classes_and_properties():
    callargs = [
        _ca(
            "c:@F@init_module_emccanon#",
            "c:@N@boost@N@python@F@def<#*Fv()>#*1C#S0_#",
            [{"s": "CHANGE_TOOL"}, {"fn": "c:@F@CHANGE_TOOL#", "name": "CHANGE_TOOL"}],
        ),
        _ca(BOOST_INIT, f"{CLS}@F@class_#*1C#", [{"s": "Interp"}, {"enum": "no_init"}], 2),
        _ca(
            BOOST_INIT,
            f"{CLS}@F@def<# >#*1C#S3_#",
            [{"s": "synch"}, {"fn": "c:@S@Interp@F@synch#", "name": "Interp::synch"}],
            3,
        ),
        _ca(
            BOOST_INIT,
            f"{CLS}@F@add_property<#*Fb(#&S0_)#",
            [{"s": "toolchange_flag"}, {"fn": "get_f", "name": "g"}, {"fn": "set_f", "name": "s"}],
            4,
        ),
    ]
    lift = rules.Lift()
    cppbind.boost_python_modules(lift, callargs, B)
    kinds = {k: e.kind for k, e in lift.endpoints.items()}
    assert kinds == {
        "ep:py:emccanon": "module",
        "ep:py:emccanon.CHANGE_TOOL": "function",
        "ep:py:interpreter": "module",
        "ep:py:interpreter.Interp": "type",
        "ep:py:interpreter.Interp.synch": "method",
        "ep:py:interpreter.Interp.toolchange_flag": "attribute",
    }
    impl = {(lk.src, lk.dst, lk.props["role"]) for lk in lift.links if lk.rel == "IMPLEMENTS"}
    assert ("c:@F@CHANGE_TOOL#", "ep:py:emccanon.CHANGE_TOOL", "call") in impl
    assert ("set_f", "ep:py:interpreter.Interp.toolchange_flag", "set") in impl


def test_pybind11_and_callbacks():
    gc = "src/emc/rs274ngc/gcodemodule.cc"
    feed = "c:@S@CallbackCanon@F@straight_feed#I#"
    callargs = [
        _ca(PYB_INIT, "c:@N@pybind11@S@module_@F@def<#$lambda#", [{"s": "parse"}, None], 1, gc),
        _ca(
            PYB_INIT, "c:@N@pybind11@N@detail@S@object_api@F@attr#*1C#", [{"s": "MAX_ERROR"}], 2, gc
        ),
        _ca(feed, "c:gcodemodule.cc@F@forward9#*1C#", [{"s": "straight_feed"}, None], 315, gc),
        _ca("c:@F@CHANGE_TOOL_NUMBER#I#", "c:@N@pybind11@F@hasattr#", [None, {"s": "__x"}], 9, gc),
        _ca(feed, "c:x@F@forward9#*1C#", [{"s": "elsewhere"}], 1, "src/other.cc"),
    ]
    lift = rules.Lift()
    cppbind.pybind11_modules(lift, callargs, B)
    methods = {"straight_feed": ["rs274.interpret.Translated.straight_feed"]}
    cppbind.python_callbacks(lift, callargs, {gc: "gcode.canon"}, methods, B)
    assert set(lift.endpoints) == {
        "ep:py:gcode",
        "ep:py:gcode.parse",
        "ep:py-callback:gcode.canon.straight_feed",
    }
    rels = {(lk.rel, lk.src, lk.props.get("trust")) for lk in lift.links if "callback" in lk.dst}
    assert rels == {
        ("USES", feed, "exact"),
        ("IMPLEMENTS", "rs274.interpret.Translated.straight_feed", "pattern"),
    }
    assert not [lk for lk in lift.links if lk.rel == "IMPLEMENTS" and lk.dst == "ep:py:gcode.parse"]


def test_python_uses_skips_builtin_names_and_counts_python_methods():
    lift = rules.Lift()
    lift.endpoint("py", "linuxcnc.stat.poll", "method", B)
    lift.endpoint("py", "hal.item.get", "method", B)
    calls = [
        {"src": "m.f", "tier": "name", "name": "poll", "line": 1, "col": 0},
        {"src": "m.f", "tier": "name", "name": "get", "line": 2, "col": 0},
    ]
    rules.python_uses(lift, calls, {"m.f": "PyFunc"}, {}, {"poll": ["m.Fake.poll"]})
    (use,) = [lk for lk in lift.links if lk.rel == "USES"]
    assert (use.dst, use.props["candidates"], use.props["py_candidates"]) == (
        "ep:py:linuxcnc.stat.poll",
        1,
        1,
    )
    assert lift.notes["uses_name_builtin"] == 1
