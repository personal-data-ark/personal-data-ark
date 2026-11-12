# Sourced by the hooks: sets PDA_PYTHON to a Python 3.9+ found on PATH, or leaves it empty.
# Windows' "python3" shortcut that only opens the Store fails the version test, so it is skipped.
PDA_PYTHON=""
for candidate in python3 python py; do
    if command -v "$candidate" >/dev/null 2>&1 &&
        "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
        PDA_PYTHON="$candidate"
        break
    fi
done
