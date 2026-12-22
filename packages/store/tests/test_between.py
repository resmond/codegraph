"""cg-writers-between: the meeting, the chop and the writers, on a small flow without a database.

def top():               # blocks t0 -> t1 -> (t2 | t3) -> t4, t4 loops back to t1
    load()               # t1 calls load
    if c: fix()          # t2 calls fix
    else: log()          # t3 calls log
    save()               # t4 calls save, then back to t1 or out
def save(): check()      # check is B, load is A
def fix(): helper()      # helper writes the field
"""

from codegraph_store.between import Block, Write, ancestors, between, chop, innermost


class Flow:
    def __init__(self, blocks):
        self.by_fn = {}
        for b in blocks:
            self.by_fn.setdefault(b.fn, []).append(b)

    def callers(self, fns):
        return {
            f: {b.fn for bs in self.by_fn.values() for b in bs for c, _ in b.calls if c == f}
            for f in fns
        }

    def blocks(self, fns):
        return {f: self.by_fn.get(f, []) for f in fns}

    def calls(self, fns):
        return {f: [c for b in self.by_fn.get(f, []) for c in b.calls] for f in fns}


def blk(fn, key, line, end=None, nexts=(), calls=()):
    return Block(
        f"{fn}#{key}", fn, line, end or line, tuple(f"{fn}#{n}" for n in nexts), tuple(calls)
    )


TOP = [
    blk("top", "t0", 1, nexts=["t1"]),
    blk("top", "t1", 2, nexts=["t2", "t3"], calls=[("load", (2,))]),
    blk("top", "t2", 3, nexts=["t4"], calls=[("fix", (3,))]),
    blk("top", "t3", 4, nexts=["t4"], calls=[("log", (4,))]),
    blk("top", "t4", 5, nexts=["t1", "x"], calls=[("save", (5,))]),
    blk("top", "x", 6),
]
REST = [
    blk("save", "entry", 10, calls=[("check", (10,))]),
    blk("fix", "entry", 20, calls=[("helper", (20,))]),
    blk("helper", "entry", 30),
    blk("log", "entry", 40),
    blk("load", "entry", 50),
    blk("check", "entry", 60),
]


def test_the_chop_keeps_what_lies_between_and_follows_the_loop():
    assert chop(TOP, ["top#t1"], ["top#t4"]) == {"top#t1", "top#t2", "top#t3", "top#t4"}
    # round the loop: t3 too, since t4 -> t1 -> t3 -> t4 -> t1 -> t2 is a code-path
    assert chop(TOP, ["top#t4"], ["top#t2"]) == {"top#t4", "top#t1", "top#t2", "top#t3"}
    assert chop(TOP, ["top#x"], ["top#t1"]) == set()


def test_ancestors_go_up_calls_with_their_distance():
    up, cut = ancestors({"check"}, Flow(TOP + REST), depth=4)
    assert up == {"check": 0, "save": 1, "top": 2} and not cut


def test_a_writer_down_a_call_in_the_chop_is_found_with_its_path():
    writes = [Write("helper", (30,), ("assign",))]
    ans = between(Flow(TOP + REST), {"load"}, {"check"}, writes)
    (m,) = ans.meetings
    assert m.fn == "top" and m.a_lines == [2] and m.b_lines == [5]
    (w,) = m.writers
    assert w.fn == "helper" and w.lines == [30] and w.ops == ["assign"]
    assert w.path == [("top", 3), ("fix", 20)] and not w.in_meeting
    assert ans.limits  # the limits travel with every answer


def test_in_the_meeting_function_only_writes_inside_the_chop_count():
    outside = blk("top2", "y", 1, nexts=["a"])
    a = blk("top2", "a", 2, nexts=["w"], calls=[("load", (2,))])
    w = blk("top2", "w", 3, nexts=["b"])
    b = blk("top2", "b", 4, nexts=["z"], calls=[("check", (4,))])
    z = blk("top2", "z", 5)
    writes = [Write("top2", (1, 3, 5), ("assign",))]  # by function: lines 1 and 5 are outside
    (m,) = between(Flow([outside, a, w, b, z] + REST), {"load"}, {"check"}, writes).meetings
    assert [(x.fn, x.lines, x.in_meeting) for x in m.writers] == [("top2", [3], True)]


def test_no_meeting_when_b_only_comes_before_a():
    first = blk("f", "a", 1, nexts=["b"], calls=[("check", (1,))])
    then = blk("f", "b", 2, calls=[("load", (2,))])
    assert between(Flow([first, then] + REST), {"load"}, {"check"}, []).meetings == []


def test_a_meeting_inside_one_call_to_a_lower_one_is_left_to_it():
    outer = blk("outer", "entry", 1, nexts=["entry"], calls=[("top", (1,))])  # calls top in a loop
    ans = between(
        Flow(TOP + REST + [outer]), {"load"}, {"check"}, [Write("helper", (30,), ("assign",))]
    )
    assert [m.fn for m in ans.meetings] == ["top"]


def test_a_write_line_belongs_to_the_smallest_block_over_it():
    whole = blk("g", "if", 1, end=9)
    inner = blk("g", "body", 3, end=4)
    assert innermost([whole, inner], 3).id == "g#body" and innermost([whole, inner], 7).id == "g#if"
