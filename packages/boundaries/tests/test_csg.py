"""Boundary B rules (the CSG format) on small records and source texts."""

from __future__ import annotations

from codegraph_boundaries import csg, rules

B = "freecad-openscad"
CYL = "c:@S@CylinderNode@F@toString#1"
OP = "c:@S@CsgOpNode@F@name#1"

TOKENS = "reserved = ('cylinder', 'union', 'true', 'points', 'glide')\n"
GRAMMAR = '''
def p_cylinder_action(p):
    'cylinder_action : cylinder LPAREN keywordargument_list RPAREN SEMICOL'
    h = float(p[3]['h'])
    c = p[3].get('center', 'false')
    doc.addObject("Part::Cylinder", "cylinder")

def p_boolean(p):
    """boolean : true
               | false"""

def p_union_action(p):
    'union_action : union LPAREN RPAREN OBRACE block_list EBRACE'
'''
EXPORT = """
def process_object(csg, ob):
    csg.write("cylinder($fn = 0, " + fafs + ", h = " + str(h) + ", r1 = " + r + ");\\n")
    csg.write("}\\n")
    def inner():
        csg.write("union() {\\n")
"""


def links(lift, **match):
    return [
        lk
        for lk in lift.links
        if all(getattr(lk, k, lk.props.get(k)) == v for k, v in match.items())
    ]


def test_openscad_writer_from_tostring_and_name():
    callargs = [
        {
            "src": CYL,
            "callee": "op<<",
            "site": "src/core/primitives.cc:412:3",
            "args": [None, {"s": "cylinder("}],
        },
        {
            "src": CYL,
            "callee": "op<<",
            "site": "src/core/primitives.cc:412:3",
            "args": [None, {"s": ", h = "}],
        },
        {
            "src": CYL,
            "callee": "op<<",
            "site": "src/core/primitives.cc:413:3",
            "args": [None, {"s": ", r1 = "}],
        },
    ]
    rets = [
        {"src": OP, "site": "src/core/CsgOpNode.cc:70:40", "s": "union"},
        {"src": OP, "site": "src/core/CsgOpNode.cc:75:3", "s": "internal_error"},
    ]
    lift = rules.Lift()
    csg.openscad_writers(lift, rets, callargs, B)
    assert set(lift.endpoints) == {
        "ep:csg-node:cylinder",
        "ep:csg-param:cylinder.h",
        "ep:csg-param:cylinder.r1",
        "ep:csg-node:union",
    }
    (emit,) = links(lift, rel="USES", dst="ep:csg-node:cylinder")
    assert (emit.src_label, emit.src, emit.props["role"], emit.props["params"]) == (
        "Function",
        CYL,
        "emits",
        ["h", "r1"],
    )
    (decl,) = links(lift, rel="DECLARES", dst="ep:csg-node:union")
    assert (decl.src_label, decl.src) == ("Class", "c:@S@CsgOpNode")


def test_ply_grammar_and_exporter():
    lift = rules.Lift()
    reserved = csg.reserved_tokens(TOKENS)
    mod = "Mod.OpenSCAD.importCSG"
    nodes = csg.ply_grammar(lift, "importCSG.py", mod, GRAMMAR, reserved, B)
    assert nodes == {"cylinder", "union"}  # `true` is a token, not a node
    (parse,) = links(lift, rel="USES", dst="ep:csg-node:cylinder")
    assert parse.src == f"{mod}.p_cylinder_action"
    assert parse.props["params"] == ["center", "h"]
    assert parse.props["creates"] == ["Part::Cylinder"]
    assert parse.props["evidence"] == ["importCSG.py:2"]
    assert links(lift, rel="USES", dst="ep:csg-param:cylinder.center")

    csg.csg_emitters(lift, "exportCSG.py", "Mod.OpenSCAD.exportCSG", EXPORT, nodes, B)
    (emit,) = links(lift, rel="USES", role="emits", dst="ep:csg-node:cylinder")
    assert emit.src == "Mod.OpenSCAD.exportCSG.process_object"
    assert emit.props["params"] == ["$fn", "h", "r1"]
    (inner,) = links(lift, rel="USES", role="emits", dst="ep:csg-node:union")
    assert inner.src == "Mod.OpenSCAD.exportCSG.process_object.inner"
