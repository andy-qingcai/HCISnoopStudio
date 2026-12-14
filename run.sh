#!/bin/sh
# Dev launcher. CLI commands accept any Python >=3.9; GUI needs tkinter.
set -eu

case "${1:-gui}" in
    info|scan|query|export|btsnooz|selftest|--version|-h|--help)
        HEADLESS=1
        ;;
    *)
        HEADLESS=0
        ;;
esac

if [ "$HEADLESS" -eq 1 ]; then
    for candidate in "${HCI_PYTHON:-}" python3 /usr/bin/python3 python3.13 python3.12 python3.11; do
        [ -n "$candidate" ] || continue
        if command -v "$candidate" >/dev/null 2>&1 && \
           "$candidate" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
            exec "$candidate" -m hci_analyzer "$@"
        fi
    done
    echo "No Python 3.9+ interpreter found." >&2
    exit 1
fi

for candidate in "${HCI_PYTHON:-}" python3 /usr/bin/python3 python3.13 python3.12 python3.11; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c "import tkinter" >/dev/null 2>&1; then
        exec "$candidate" -m hci_analyzer "$@"
    fi
done

echo "GUI needs a Python interpreter with tkinter." >&2
echo "macOS: try /usr/bin/python3, or 'brew install python-tk@3.14'." >&2
echo "CLI still works: ./run.sh info <file-or-folder>" >&2
exit 1
