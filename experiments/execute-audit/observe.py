"""What each object's recompute really changes, while one of FreeCAD's test modules runs.

    AUDIT_MODULE=TestPartApp AUDIT_OUT=part.json QT_QPA_PLATFORM=offscreen FreeCADCmd observe.py

Run by check.py. A document observer keeps every change made while a document recomputes, until
FreeCAD says which object was just recomputed: the changes since the last such signal are its
doing. An object recomputed from inside another's execute() is signalled first and takes the
outer one's earlier changes with it, so a few changes are credited to the wrong object.
"""

import collections
import json
import os
import unittest

import FreeCAD

counts = collections.Counter()
recomputed = collections.Counter()


def kind(obj):
    proxy = getattr(obj, "Proxy", None)
    if proxy is not None and not isinstance(proxy, (str, int)):
        return f"py:{type(proxy).__module__}.{type(proxy).__name__}|{obj.TypeId}"
    return obj.TypeId


class Observer:
    def __init__(self):
        self.depth, self.events = 0, []

    def slotBeforeRecomputeDocument(self, _doc):
        self.depth, self.events = self.depth + 1, []

    def slotRecomputedDocument(self, _doc):
        self.depth, self.events = max(0, self.depth - 1), []

    def _add(self, what, obj, name=""):
        if self.depth:
            try:
                self.events.append((what, obj.Document.Name, obj.Name, kind(obj), name))
            except Exception:
                self.events.append((what, "", "", "?", name))

    def slotChangedObject(self, obj, prop):
        self._add("changed", obj, prop)

    def slotCreatedObject(self, obj):
        self._add("created", obj)

    def slotDeletedObject(self, obj):
        self._add("deleted", obj)

    def slotAppendDynamicProperty(self, obj, prop):
        self._add("property-added", obj, prop)

    def slotRemoveDynamicProperty(self, obj, prop):
        self._add("property-removed", obj, prop)

    def slotOpenTransaction(self, _doc, _name):
        if self.depth:
            self.events.append(("transaction", "", "", "", ""))

    def slotRecomputedObject(self, obj):
        me, (events, self.events) = kind(obj), (self.events, [])
        recomputed[me] += 1
        new = {e[1:3] for e in events if e[0] == "created"}
        for what, doc, name, other, prop in events:
            who = "own" if (doc, name) == (obj.Document.Name, obj.Name) else "other"
            if who == "other" and (doc, name) in new and what == "changed":
                who = "new"
            counts[(me, what, who, other if who == "other" else "", prop)] += 1


observer = Observer()
FreeCAD.addDocumentObserver(observer)
try:
    suite = unittest.defaultTestLoader.loadTestsFromName(os.environ["AUDIT_MODULE"])
    result = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, "w")).run(suite)
    ran = [result.testsRun, len(result.failures), len(result.errors)]
finally:
    with open(os.environ["AUDIT_OUT"], "w") as fh:
        json.dump(
            {
                "tests": ran,
                "recomputed": dict(recomputed),
                "changes": [[*k, n] for k, n in counts.items()],
            },
            fh,
        )
os._exit(0)
