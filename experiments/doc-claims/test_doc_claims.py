import rules

PAGE = """=== [JOINT_<num>] Sections(((x)))

* `OUTPUT_SCALE = 1.000`
* `OUTPUT_OFFSET = 0.000`
+
These two values are the scale and offset.

* `RATE = 3` - (real) Default is 3.
=== [FILTER] Section
* `FILTER_PROGRESS=%d` +
  Printed by a filter.
"""


def one(file, text, key):
    (u,) = rules.uses_in(file, text, key)
    return u.kind, u.section, u.default


def test_entries_share_the_text_that_follows_and_keep_their_lines():
    scale, offset, rate = rules.entries(PAGE)
    assert (scale.key, scale.first, scale.last) == ("OUTPUT_SCALE", 3, 6)
    assert "scale and offset" in scale.text and "scale and offset" in offset.text
    assert (rate.section, rate.default) == ("JOINT_<num>", "3")


def test_the_ways_code_reads_a_setting():
    assert one("a.cc", 'x = ini.findRealV("FERROR", jointSection, 1.0);', "FERROR") == (
        "read",
        "",
        "1.0",
    )
    assert one("a.py", 'i.getint("DISPLAY", "ARCS", fallback=64)', "ARCS") == (
        "read",
        "DISPLAY",
        "64",
    )
    assert one("a.py", 'real("DISPLAY", "SECONDS")', "SECONDS")[0] == "read"
    assert one("a.tcl", 'set h [emc_ini "HELP_FILE" "DISPLAY"]', "HELP_FILE")[0] == "read"
    assert one("a.tcl", "if [info exists ::TRAJ(UNITS)] {", "UNITS") == ("read", "TRAJ", "")
    assert one("a.hal", "setp p.scale [JOINT_0]OUTPUT_SCALE", "OUTPUT_SCALE") == (
        "hal",
        "JOINT_0",
        "",
    )
    assert one("a.py", 'print("setp  "+p+".scale [%s_%d]ENC"% (t, n))', "ENC")[0] == "hal"


def test_what_is_not_a_read():
    assert one("a.cc", "// [JOINT_n]FERROR <real>", "FERROR")[0] == "mention"
    assert one("a.py", 'print("FERROR = 1", file=file)', "FERROR")[0] == "write"
    assert rules.uses_in("a.cc", 'ini.findRealV("MIN_FERROR", s)', "FERROR") == []


def test_grades():
    scale, offset, rate = rules.entries(PAGE)
    assert [c.grade for c in rules.grade(offset, [], "2026-01-01", {})] == ["contradicted"]
    now = rules.uses_in("a.cc", 'ini.findRealV("RATE", sec, 5)', "RATE")
    then = rules.uses_in("a.cc", 'ini.findRealV("RATE", sec, 3)', "RATE")
    now[0].date = "2026-02-01"
    assert [c.grade for c in rules.grade(rate, now, "2026-01-01", {"a.cc": then})] == [
        "contradicted",
        "changed",
    ]
    assert rules.grade(rate, then, "2026-01-01", {}) == []
