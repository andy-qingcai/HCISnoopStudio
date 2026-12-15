"""Build the team distribution (stdlib-only: zipapp + launchers + zip bundle).

    python3 tools/build_dist.py

Outputs under dist/:
    hci_snoop_studio.pyz          single-file executable (python3 <pyz> ...)
    hci-studio                    launcher that picks a Python with tkinter
    HCI Snoop Studio.command      macOS double-click launcher
    install.sh                    copy into ~/.local and link ~/.local/bin/hci-studio
    README.txt                    quick start for teammates
    hci-snoop-studio-<ver>.zip    everything above + README/docs for sharing
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tarfile
import tempfile
import zipapp
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hci_analyzer import __version__  # noqa: E402

DIST = os.path.join(ROOT, "dist")
PYZ_NAME = "hci_snoop_studio.pyz"

LAUNCHER = r'''#!/bin/sh
# HCI Snoop Studio launcher. CLI needs Python 3.9+; GUI needs tkinter.
set -eu
SELF="$0"
while [ -L "$SELF" ]; do
    LINK=$(readlink "$SELF")
    case "$LINK" in
        /*) SELF="$LINK" ;;
        *)  SELF="$(dirname "$SELF")/$LINK" ;;
    esac
done
DIR=$(cd "$(dirname "$SELF")" && pwd)
PYZ="$DIR/hci_snoop_studio.pyz"
case "${1:-gui}" in
    info|scan|query|export|btsnooz|selftest|--version|-h|--help) HEADLESS=1 ;;
    *) HEADLESS=0 ;;
esac
for candidate in "${HCI_PYTHON:-}" python3 /usr/bin/python3 python3.13 python3.12 python3.11; do
    [ -n "$candidate" ] || continue
    if ! command -v "$candidate" >/dev/null 2>&1; then
        continue
    fi
    if [ "$HEADLESS" -eq 1 ]; then
        if "$candidate" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
            exec "$candidate" "$PYZ" "$@"
        fi
    else
        if "$candidate" -c "import tkinter" >/dev/null 2>&1; then
            exec "$candidate" "$PYZ" "$@"
        fi
    fi
done
if [ "$HEADLESS" -eq 1 ]; then
    echo "No Python 3.9+ interpreter found." >&2
else
    echo "GUI needs a Python interpreter with tkinter." >&2
    echo "macOS: /usr/bin/python3 or brew install python-tk@3.14." >&2
    echo "CLI: hci-studio info <file-or-folder>" >&2
fi
exit 1
'''

COMMAND = r'''#!/bin/bash
SELF="$0"
while [ -L "$SELF" ]; do
    LINK=$(readlink "$SELF")
    case "$LINK" in
        /*) SELF="$LINK" ;;
        *)  SELF="$(dirname "$SELF")/$LINK" ;;
    esac
done
DIR="$(cd "$(dirname "$SELF")" && pwd)"
exec "$DIR/hci-studio" "$@"
'''

INSTALL = r'''#!/bin/sh
# Install a personal copy: ~/.local/share/hci-snoop-studio + ~/.local/bin/hci-studio
set -eu
SELF="$0"
while [ -L "$SELF" ]; do
    LINK=$(readlink "$SELF")
    case "$LINK" in
        /*) SELF="$LINK" ;;
        *)  SELF="$(dirname "$SELF")/$LINK" ;;
    esac
done
DIR=$(cd "$(dirname "$SELF")" && pwd)
PREFIX="${1:-$HOME/.local}"
SHARE="$PREFIX/share/hci-snoop-studio"
BIN="$PREFIX/bin"
mkdir -p "$SHARE" "$BIN"
cp "$DIR/hci_snoop_studio.pyz" "$DIR/hci-studio" "$SHARE/"
chmod +x "$SHARE/hci_snoop_studio.pyz" "$SHARE/hci-studio"
ln -sf "$SHARE/hci-studio" "$BIN/hci-studio"
echo "installed: $BIN/hci-studio"
echo "ensure $BIN is in PATH, then run: hci-studio"
'''

README = """HCI Snoop Studio {version}
==========================

纯 Python 标准库的 Android 蓝牙 HCI 日志分析器（GUI + CLI），无需 pip 安装任何包。
需要 Python 3.9+；GUI 需要解释器自带 tkinter（macOS 可用 /usr/bin/python3）。

快速开始
--------
  ./hci-studio                       # 打开 GUI
  ./hci-studio samples/demo.btsnoop  # GUI 直接打开日志
  ./hci-studio info <文件或文件夹>
  ./hci-studio scan <文件夹> --json
  ./hci-studio query <文件或文件夹> --query "uuid:1812 value:/0100/" --json
  ./hci-studio export <文件或文件夹> --out out.csv \\
      --query "att_handle:0x0014" --from +0.1s --to +1.0s

也可以直接： python3 hci_snoop_studio.pyz selftest

文件夹导入
----------
支持目录、bugreport .zip、.gz、btsnooz（原始/base64/bugreport 文本）。
目录内多个 btsnoop 日志（含 .last/.filtered）会按时间归并、去除旋转日志重复记录。

命令返回码
----------
0 成功；2 参数/格式/IO 错误；3 使用 --fail-empty 且结果为空。

安装到 PATH（可选）
-------------------
  sh install.sh            # -> ~/.local/bin/hci-studio
  sh install.sh /usr/local # 需要写权限

文档
----
README.md / docs/（ADR、格式调研、查询语法、CSV 列定义、性能）
"""


def _copy_package(staging: str) -> None:
    source = os.path.join(ROOT, "hci_analyzer")
    target = os.path.join(staging, "hci_analyzer")

    def ignore(directory, names):
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]

    shutil.copytree(source, target, ignore=ignore)
    with open(os.path.join(staging, "__main__.py"), "w", encoding="utf-8") as handle:
        handle.write(
            "import sys\n"
            "from hci_analyzer.presentation.cli import main\n"
            "if __name__ == '__main__':\n"
            "    sys.exit(main())\n"
        )


def _write_executable(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def build() -> int:
    shutil.rmtree(DIST, ignore_errors=True)
    os.makedirs(DIST)
    staging = tempfile.mkdtemp(prefix="hci_dist_")
    try:
        _copy_package(staging)
        pyz_path = os.path.join(DIST, PYZ_NAME)
        zipapp.create_archive(
            staging, pyz_path,
            interpreter="/usr/bin/env python3",
            compressed=True,
        )
        os.chmod(pyz_path, 0o755)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    launcher = os.path.join(DIST, "hci-studio")
    _write_executable(launcher, LAUNCHER)
    _write_executable(os.path.join(DIST, "HCI Snoop Studio.command"), COMMAND)
    _write_executable(os.path.join(DIST, "install.sh"), INSTALL)
    with open(os.path.join(DIST, "README.txt"), "w", encoding="utf-8") as handle:
        handle.write(README.format(version=__version__))

    bundle = os.path.join(DIST, "hci-snoop-studio-%s.zip" % __version__)
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("README.md", "pyproject.toml"):
            archive.write(os.path.join(ROOT, name), name)
        for name in os.listdir(DIST):
            path = os.path.join(DIST, name)
            if name == os.path.basename(bundle) or not os.path.isfile(path):
                continue
            archive.write(path, name)
        sample = os.path.join(ROOT, "samples", "demo.btsnoop")
        if os.path.exists(sample):
            archive.write(sample, "samples/demo.btsnoop")
        docs = os.path.join(ROOT, "docs")
        for directory, _dirs, files in os.walk(docs):
            for name in files:
                path = os.path.join(directory, name)
                archive.write(path, os.path.relpath(path, ROOT))

    # Full source + runnable bundle (clean top-level directory).
    prefix = "HCISnoopStudio-%s" % __version__
    release_files = _release_files()
    full_zip = os.path.join(DIST, "HCISnoopStudio-%s.zip" % __version__)
    with zipfile.ZipFile(full_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for src, rel in release_files:
            archive.write(src, prefix + "/" + rel)
    full_tar = os.path.join(DIST, "HCISnoopStudio-%s.tar.gz" % __version__)
    with tarfile.open(full_tar, "w:gz") as archive:
        for src, rel in release_files:
            archive.add(src, arcname=prefix + "/" + rel, recursive=False)

    print("dist built:")
    for name in sorted(os.listdir(DIST)):
        path = os.path.join(DIST, name)
        print("  %-32s %8.1f KB" % (name, os.path.getsize(path) / 1024.0))
    return 0


def _release_files():
    """Tracked source tree + built launchers/pyz, excluding caches and dist."""
    items = []
    dist_artifacts = ("hci_snoop_studio.pyz", "hci-studio",
                      "HCI Snoop Studio.command", "install.sh", "README.txt")
    for name in dist_artifacts:
        path = os.path.join(DIST, name)
        if os.path.exists(path):
            items.append((path, name))
    for name in ("README.md", "pyproject.toml", "Makefile", "run.sh", ".gitignore"):
        path = os.path.join(ROOT, name)
        if os.path.exists(path):
            items.append((path, name))
    sample = os.path.join(ROOT, "samples", "demo.btsnoop")
    if os.path.exists(sample):
        items.append((sample, "samples/demo.btsnoop"))
    for directory in ("hci_analyzer", "tests", "tools", "docs"):
        base = os.path.join(ROOT, directory)
        for current, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs
                             if d != "__pycache__" and not d.startswith("."))
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo")) or name == ".DS_Store":
                    continue
                path = os.path.join(current, name)
                if os.path.isfile(path):
                    items.append((path, os.path.relpath(path, ROOT)))
    return items


if __name__ == "__main__":
    sys.exit(build())
