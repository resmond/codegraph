# Does the documentation still agree with the code?

A trial on one page: LinuxCNC's INI guide (`docs/src/config/ini-config.adoc`, at `56a6aefab2`,
2026-12-13). Each documented setting is a claim. A program finds the code that reads the setting,
compares, and shows the original text, unchanged and attributed, beside our caveats. No LLM.

`run.py` says how to run it. The page it writes quotes LinuxCNC's documentation, so it stays out of
this repository. `rules.py` holds the rules, `test_doc_claims.py` their tests.

## Result

204 settings, 1,009 places that read one. Caveats on 6 settings, each then checked by hand:

| Caveat | Found | By hand |
|---|---:|---|
| **contradicted**: nothing reads it, it is read from another section, or the default differs | 1 | right: `[JOINT_n]OUTPUT_OFFSET` |
| **unsaid**: no default given, and programs assume different ones | 5 | 4 worth a look, 1 wrong |
| **changed**: the default changed after the text was written | 0 | - |

- **`OUTPUT_OFFSET`**: the guide says it is subtracted from the output before the D/A converter.
  No code and no sample HAL file reads it; 12 sample configurations set it. Its partner
  `OUTPUT_SCALE` is read by sample HAL files. A user's own HAL file could still read it.
- **`[DISPLAY]MAX_FEED_OVERRIDE`**, left out of the INI file: motion and AXIS assume 1.0, the
  Python `iniinfo` 1.5, GladeVCP's override widget 2.0.
- The other unsaid ones: `[TRAJ]MAX_LINEAR_VELOCITY`, `[AXIS_x]MAX_VELOCITY` (halui 1.0, `iniinfo` 5),
  `[JOINT_n]HOME_SEQUENCE` (motion 999, `iniinfo` 0). Wrong: `[SPINDLE_n]HOME_SEQUENCE`, where
  the joint's reads were counted.
- The stated default could be compared for 19 settings; all 19 agree.

## What it taught

- **The first run was mostly wrong.** It called 7 settings contradicted; 1 was. The other 6 were
  reads the rules did not know (a helper function, Tcl, a header folder, HAL written by PnCconf)
  and a line that is no setting. "Nothing reads it" is only as good as the list of ways to read.
- **Age says little.** "Code that reads it changed since" held for 107 settings, mostly because
  one commit replaced the INI parser (2026-04-11). "A new program reads it" was as noisy. What
  the code did when the text was written, against now, is the useful comparison.
- **The graph gave only the name of the function around a read**, for 657 of the 1,009. Which
  settings a function reads is not in it (`docs/graph-gaps.md`, 2026-12-13).

## Limits

- 20 settings without a caveat were drawn and their first read looked at; no wrong one was seen.
  That is no measure of what was missed.
- A section decided at run time matches any section, so joint, axis and spindle settings of the
  same name are mixed.
- The prose is not checked: only whether a setting is read, from where, and its default.
