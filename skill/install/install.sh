#!/usr/bin/env bash
# Install rhino-sock-skill as an agent skill for pi and/or Prime Agent.
#
# Targets (auto-detected by default; pass one or more to force):
#   prime-agent  global:  ~/.prime/agent/skills/rhino-sock-skill
#                project: .prime/agent/skills/rhino-sock-skill   (with --project)
#   pi           global:  ~/.pi/agent/skills/rhino-sock-skill
#                project: .pi/skills/rhino-sock-skill            (with --project)
#
# Symlinks by default (edits in the repo apply immediately); use --copy
# to copy the tree instead.
#
# Usage:
#   ./install/install.sh                 # auto-detect, global, symlink
#   ./install/install.sh prime-agent pi  # explicit targets
#   ./install/install.sh --copy          # copy, not symlink
#   ./install/install.sh --project       # project-level dirs relative to $PWD
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NAME="rhino-sock-skill"
COPY=0
PROJECT=0
WANT_PRIME_AGENT=0
WANT_PI=0

usage() { sed -n '2,15p' "${BASH_SOURCE[0]}"; exit "${1:-0}"; }

for arg in "$@"; do
    case "$arg" in
        prime-agent|prime) WANT_PRIME_AGENT=1 ;;
        pi)                WANT_PI=1 ;;
        --copy)            COPY=1 ;;
        --project)         PROJECT=1 ;;
        -h|--help)         usage 0 ;;
        *) echo "unknown argument: $arg" >&2; usage 1 ;;
    esac
done

BASE_DIR="$HOME"
[ "$PROJECT" = 1 ] && BASE_DIR="$(pwd)"

install_to() {
    local dest_root="$1"
    local dest="$dest_root/$NAME"
    mkdir -p "$dest_root"
    if [ -e "$dest" ] || [ -L "$dest" ]; then
        if [ -L "$dest" ] && [ "$(readlink -f "$dest")" = "$(readlink -f "$ROOT")" ]; then
            echo "already installed: $dest -> $ROOT (skipped)"
            return 0
        fi
        echo "refusing to overwrite existing $dest (remove it first)" >&2
        return 1
    fi
    if [ "$COPY" = 1 ]; then
        cp -r "$ROOT" "$dest"
        echo "copied    $ROOT -> $dest"
    else
        ln -s "$ROOT" "$dest"
        echo "symlinked $ROOT -> $dest"
    fi
}

# Auto-detect when no target was named.
if [ "$WANT_PRIME_AGENT" = 0 ] && [ "$WANT_PI" = 0 ]; then
    detected=0
    if [ -d "$BASE_DIR/.prime/agent/skills" ]; then WANT_PRIME_AGENT=1; detected=1; fi
    if [ -d "$BASE_DIR/.pi/agent/skills" ];        then WANT_PI=1; detected=1; fi
    if [ "$detected" = 0 ]; then
        echo "no known skill directory found under $BASE_DIR." >&2
        echo "Pass a target explicitly, e.g.:  $0 prime-agent" >&2
        exit 1
    fi
fi

if [ "$WANT_PRIME_AGENT" = 1 ]; then
    install_to "$BASE_DIR/.prime/agent/skills"
    if [ "$PROJECT" = 0 ]; then
        echo "note: Prime Agent installs the Python package into its kernel"
        echo "      venv automatically at the next session start."
    fi
fi

if [ "$WANT_PI" = 1 ]; then
    install_to "$BASE_DIR/.pi/agent/skills"
fi

echo ""
echo "done. Verify:"
echo "  pi:          /skill:$NAME (in an interactive pi session)"
echo "  prime-agent: restart the session, then help(rhino_sock_skill) in the kernel"
echo ""
echo "Rhino side: start $NAME/rhino_server.py in Rhino's Python editor,"
echo "then test:  cd $ROOT && python -m rhino_sock_skill ping"
