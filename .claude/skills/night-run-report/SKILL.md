---
name: night-run-report
description: Read and report the result of codegraph's night run (scripts/nightly.sh) or a pipeline.sh run - which steps passed, failed or were skipped, the queued tasks, the baselines and post-run hooks - against what was expected. Use when asked to check the night run, the morning summary, or whether a run has finished.
---

# Report a night run

1. **Has it run?** `date`; `systemctl --user list-timers codegraph-nightly.timer` (next and last
   run); `systemctl --user is-active codegraph-nightly.service` (active = running now; "failed"
   describes the *last* run, not one pending). If the run has not happened yet, say when it will.
2. **Which summary.** `~/.cache/codegraph/nightly-latest` -> `nightly-<date>/summary.txt`
   (pipeline.sh runs: `pipeline-<time>/`). The folder is named by date, so a manual run earlier
   the same day and the 23:30 run **share one summary file**: read from the last
   `night run start` line on, and say which run you report.
3. **Per step** (`<step>: rc=N`, `skipped - reason`): list failures first with the last lines of
   `<step>.log` in the same folder; then skips with their reasons (a skip because the revision is
   already loaded is normal). Steps: sync/build/extract/load per project, `hook-<name>`, queue,
   baseline.
4. **Queue:** `queue.log`, `queue-<n>.log` per task, `queue.failed` (re-queue from it with
   `scripts/nightly.sh queue "<cmd>"`). For a worktree build, the result folder named in its log.
5. **Baseline:** the `baseline-<date>-<FreeCAD rev>/summary.txt` and `steps.log`: ctest pass/fail counts,
   include-cleaner rc and TU count, Python tests result. Compare with the previous night's.
6. **Expectations:** if the user or an open item said what this run should show (a fix to
   confirm, a new hook), check each explicitly and say met / not met / not exercised.
7. Report: one line per project (synced to, loaded or skipped), failures with cause, the
   expectation checklist, and what needs action. Do not re-run anything without being asked.
