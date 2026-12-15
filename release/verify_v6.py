"""Offline validation of the actual assembled Version 6 application."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as temp:
    home = Path(temp)
    os.environ["HOME"] = str(home)
    import app
    import update
    import prerender_v59 as render
    from types import SimpleNamespace

    assert app.VERSION == "6.0"
    assert app.source_format("1080").count("[height=1080]") >= 1
    app.APP.mkdir(parents=True, exist_ok=True)
    (app.APP / "app.py").write_text((root / "app.py").read_text())
    assert update.installed() == "6.0"
    assert update.version("v6.0") > update.version("v5.9")
    b = app.Browser(SimpleNamespace(quality=None, cinema=False, no_zoom=True, fallback=False))
    try:
        assert b.quality == "balanced" and b.source_quality == "1080"
        assert b.locked is False and b.full_buffer is True
        b.search(":quality fast")
        assert b.quality == "balanced" and b.source_quality == "1080"
        b.persist()
    finally:
        b.close()
    assert render.benchmark_profile(app.APP) is None
    assert render.profile_fps(app.APP) == 24
    help_output = subprocess.check_output([sys.executable, str(root / "app.py"), "--help"], text=True)
    assert "YouTube V6.0 Terminal Cinema" in help_output
    assert "--benchmark" in help_output
    assert "--quality" not in help_output
    assert "--cinema" not in help_output
    status = subprocess.check_output([sys.executable, str(root / "app.py"), "--benchmark-status"], text=True)
    assert "Not calibrated" in status
    print("Version 6 browser, single quality profile, update identity and noninteractive diagnostics passed.")
