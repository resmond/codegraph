"""Make the knock-on happen, for each type that can refer to a face or an edge.

    AUDIT_DIR=<audit dir> QT_QPA_PLATFORM=offscreen FreeCADCmd provoke.py

A holder of each type refers to a face (then an edge) of a cut solid; moving the cutting tool
renumbers the solid's faces, so FreeCAD rewrites the reference while the solid recomputes. What
changes in the holder then, before its own recompute, goes to ``provoked.json``; check.py
--provoked compares it with ``reactions.jsonl``. Run it again if FreeCAD crashes: it goes on after
the type that did. No test of FreeCAD's is involved.
"""

import json
import os

import FreeCAD
from FreeCAD import Vector

DIR = os.environ["AUDIT_DIR"]


class Observer:
    def __init__(self, source):
        self.source, self.events, self.during = source, [], []

    def slotChangedObject(self, obj, prop):
        self.events.append((obj.Name, prop))

    def slotRecomputedObject(self, obj):
        if obj.Name == self.source:
            self.during += self.events
        self.events = []


def solid(doc):
    box, tool = doc.addObject("Part::Box", "Stock"), doc.addObject("Part::Box", "Tool")
    tool.Length = tool.Width = 2
    tool.Height = 20
    tool.Placement.Base = Vector(4, 4, -5)
    cut = doc.addObject("Part::Cut", "Cut")
    cut.Base, cut.Tool = box, tool
    doc.recompute()
    return cut, tool


def top(shape, kind):
    """The name now of the top face, or of its edge at y = 10."""
    items = shape.Faces if kind == "Face" else shape.Edges
    for i, x in enumerate(items, 1):
        b = x.BoundBox
        if abs(b.ZMin - 10) < 1e-6 and (kind == "Face" or abs(b.YMin - 10) < 1e-6):
            return f"{kind}{i}"
    return None


def provoke(type_name, ref, kind):
    doc = FreeCAD.newDocument("Provoke", hidden=True, temp=True)
    try:
        cut, tool = solid(doc)
        holder = doc.addObject(type_name, "Holder")
        sub = top(cut.Shape, kind)
        for value in ((cut, [sub]), [(cut, [sub])], (cut, sub)):
            try:
                setattr(holder, ref, value)
                break
            except Exception:  # each link property takes its own form
                continue
        if "MapMode" in holder.PropertiesList and ref == "AttachmentSupport":
            holder.MapMode = "FlatFace" if kind == "Face" else "NormalToEdge"
        doc.recompute()
        before = repr(getattr(holder, ref))
        if "Cut" not in before and "<" not in before:
            return None
        seen = Observer(cut.Name)
        FreeCAD.addDocumentObserver(seen)
        try:
            tool.Placement.Base = Vector(-1, -1, -5)  # a notch in the corner, not a hole
            doc.recompute()
        finally:
            FreeCAD.removeDocumentObserver(seen)
        changed = sorted({p for name, p in seen.during if name == "Holder"})
        return {"type": type_name, "ref": ref, "kind": kind, "changed": changed}
    except Exception as e:
        return {"type": type_name, "ref": ref, "kind": kind, "error": str(e)[:200]}
    finally:
        FreeCAD.closeDocument(doc.Name)


import Fem  # noqa: E402, F401
import Part  # noqa: E402, F401
import PartDesign  # noqa: E402, F401
import Sketcher  # noqa: E402, F401
import TechDraw  # noqa: E402, F401

out_file, trying = os.path.join(DIR, "provoked.json"), os.path.join(DIR, "trying.json")
results = json.load(open(out_file)) if os.path.exists(out_file) else []
if os.path.exists(trying):  # the last run died here: note it and go on
    results.append({**json.load(open(trying)), "error": "crashed FreeCAD"})
    with open(out_file, "w") as fh:
        json.dump(results, fh)
done = {(r["type"], r["ref"], r["kind"]) for r in results}
crashed = {r["type"] for r in results if r["ref"] == ""}


def attempt(type_name, ref, kind, run):
    if (type_name, ref, kind) in done:
        return None
    with open(trying, "w") as fh:
        json.dump({"type": type_name, "ref": ref, "kind": kind}, fh)
    out = run()
    if ref and out:
        results.append(out)
        with open(out_file, "w") as fh:
            json.dump(results, fh)
    return out


def references(type_name):
    doc = FreeCAD.newDocument("Types", hidden=True, temp=True)
    try:
        probe = doc.addObject(type_name, "Probe")
        return [p for p in probe.PropertiesList if "Link" in probe.getTypeIdOfProperty(p)]
    except Exception:  # an abstract type
        return []
    finally:
        FreeCAD.closeDocument(doc.Name)


every = FreeCAD.newDocument("All", hidden=True, temp=True)
for name in sorted(every.supportedTypes()):  # every type, not only those the audit names
    if name in crashed:
        continue
    for ref in attempt(name, "", "", lambda n=name: references(n)) or []:
        for kind in ("Face", "Edge"):
            attempt(name, ref, kind, lambda n=name, r=ref, k=kind: provoke(n, r, k))
os.remove(trying)
with open(out_file, "w") as fh:
    json.dump(results, fh)
print("all types tried")
os._exit(0)
