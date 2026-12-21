"""A try must not write where the night run keeps its own: every place that codegraph writes to
outside the run's results folder has to be moved by NIGHTLY_WORK (scripts/nightly.sh)."""

import re
from pathlib import Path

REPO = Path(__file__).parents[3]
#: $CACHE in nightly.sh outside these uses would be shared between a try and the night run.
SHARED = ("nightly.lock", "nightly-latest", "nightly-$(date", "$CACHE/runs", 'WORK="${NIGHTLY_WORK')


def test_nightly_writes_below_work():
    code = [x.split("   #")[0] for x in (REPO / "scripts/nightly.sh").read_text().splitlines()]
    uses = [x for x in code if "$CACHE" in x and not x.lstrip().startswith("#")]
    other = [x for x in uses if not any(s in x for s in SHARED)]
    allowed = re.compile(
        r'mkdir -p "\$OUT" "\$CACHE" "\$WORK"|"\$WORK?" ?[!=]= "\$CACHE"|\$WORK [!=]= "\$CACHE"'
    )
    assert [x for x in other if not allowed.search(x)] == []


def test_history_ledger_moves_with_a_try():
    text = (REPO / "scripts/nightly.sh").read_text()
    assert 'CODEGRAPH_HISTORY="$WORK/history"' in text
    ledger = (REPO / "packages/history/src/codegraph_history/ledger.py").read_text()
    assert 'streams.state("history")' in ledger
    streams = (REPO / "packages/schema/src/codegraph_schema/streams.py").read_text()
    assert '"history": "CODEGRAPH_HISTORY"' in streams


def test_the_scripts_refuse_without_a_stream():
    import os
    import subprocess

    env = {k: v for k, v in os.environ.items() if k != "CODEGRAPH_STREAM"}
    for script in ("scripts/nightly.sh", "scripts/pipeline.sh"):
        out = subprocess.run([REPO / script, "status"], env=env, capture_output=True, text=True)
        assert out.returncode == 2 and "name the stream" in out.stderr, script
    unit = (REPO / "systemd/codegraph-nightly@.service").read_text()
    assert "Environment=CODEGRAPH_STREAM=%i" in unit
    assert "codegraph-nightly@%i.service" in (REPO / "systemd/codegraph-nightly@.timer").read_text()
