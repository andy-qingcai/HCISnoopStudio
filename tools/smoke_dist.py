"""Smoke-test the built dist/ artifacts (stdlib only)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
PYZ = os.path.join(DIST, "hci_snoop_studio.pyz")
DEMO = os.path.join(ROOT, "samples", "demo.btsnoop")


def run(*args, cwd=None):
    proc = subprocess.run([sys.executable, PYZ] + list(args), cwd=cwd,
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise SystemExit("FAILED %s\n%s\n%s" % (args, proc.stdout, proc.stderr))
    return proc


def main() -> int:
    if not os.path.exists(PYZ):
        raise SystemExit("missing %s; run tools/build_dist.py" % PYZ)
    version = run("--version").stdout.strip()
    run("selftest")
    with tempfile.TemporaryDirectory(prefix="hci_dist_") as cwd:
        data = json.loads(run("query", DEMO, "--query", "uuid:1812",
                              "--json", "--progress", "never", cwd=cwd).stdout)
        assert data["ok"] and data["matched"] >= 1
        info = json.loads(run("info", DEMO, "--json", cwd=cwd).stdout)
        assert info["ok"] and info["records"] == 39
    with zipfile.ZipFile(os.path.join(
            DIST, "hci-snoop-studio-%s.zip" % version.split()[-1])) as archive:
        names = set(archive.namelist())
        assert "hci_snoop_studio.pyz" in names
        assert "HCI Snoop Studio.command" in names
        assert "samples/demo.btsnoop" in names
        assert any(name.startswith("docs/") for name in names)
    full_zip = os.path.join(
        DIST, "HCISnoopStudio-%s.zip" % version.split()[-1])
    if os.path.exists(full_zip):
        with zipfile.ZipFile(full_zip) as archive:
            names = set(archive.namelist())
            prefix = "HCISnoopStudio-%s/" % version.split()[-1]
            for required in (prefix + "README.md",
                             prefix + "hci_analyzer/presentation/gui/theme.py",
                             prefix + "hci-studio",
                             prefix + "docs/00-roadmap.md",
                             prefix + "samples/demo.btsnoop"):
                assert required in names, required
    print("dist smoke OK:", version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
