"""Every test runs as the cadcam stream (profiles inside codegraph's package, scan-sources' own
record), configured in a temporary folder with its state under it: no test reads the machine's
real stream configuration or state folders."""

import os
import tempfile
from pathlib import Path


def pytest_configure(config):
    base = Path(tempfile.mkdtemp(prefix="codegraph-test-stream-"))
    (base / "streams").mkdir()
    (base / "streams" / "cadcam.toml").write_text(
        f'[stream]\nprofiles = "package"\n\n[state]\nroot = "{base / "state"}"\n'
    )
    os.environ["CODEGRAPH_STREAMS"] = str(base / "streams")
    os.environ["CODEGRAPH_STREAM"] = "cadcam"
    os.environ.pop("CODEGRAPH_STATE_ROOT", None)
