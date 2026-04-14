#!/usr/bin/env bash
#
# HRV Ramp Test Skill Installer (macOS / Linux)
#
# Copies this directory into ~/.claude/skills/hrv-ramp-test so Claude Code
# can discover it. Does NOT install Python packages — the analysis script
# uses PEP 723 inline dependencies, and `uv run` handles them on first use.
#
# Usage:
#   bash ~/dev/skills/hrv-ramp-test/install.sh

set -e

SKILL_NAME="hrv-ramp-test"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
DST_DIR="$HOME/.claude/skills/$SKILL_NAME"

echo ""
echo "============================================"
echo "  HRV Ramp Test Skill Installer"
echo "============================================"
echo ""
echo "Source:      $SRC_DIR"
echo "Destination: $DST_DIR"
echo ""

# -------------------------------------------
# 1. Check for uv
# -------------------------------------------
if ! command -v uv &>/dev/null; then
    echo "ERROR: uv is not installed."
    echo ""
    if [[ "$OSTYPE" == "darwin"* ]]; then
        echo "Install it with:"
        echo "  brew install uv"
    else
        echo "Install it with:"
        echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    fi
    exit 1
fi

echo "[OK] Found uv ($(uv --version))"

# -------------------------------------------
# 2. Check for existing install
# -------------------------------------------
if [ -f "$DST_DIR/skills/$SKILL_NAME/SKILL.md" ]; then
    echo ""
    echo "Skill already installed at $DST_DIR."
    read -rp "Reinstall (overwrite)? [y/N] " choice
    case "$choice" in
        y|Y) rm -rf "$DST_DIR" ;;
        *) echo "Aborted."; exit 0 ;;
    esac
fi

# -------------------------------------------
# 3. Copy tree (excluding VCS / OS cruft)
# -------------------------------------------
mkdir -p "$HOME/.claude/skills"

if command -v rsync &>/dev/null; then
    rsync -a \
        --exclude='.git' \
        --exclude='.DS_Store' \
        --exclude='__pycache__' \
        "$SRC_DIR/" "$DST_DIR/"
else
    mkdir -p "$DST_DIR"
    (cd "$SRC_DIR" && tar -cf - \
        --exclude='.git' \
        --exclude='.DS_Store' \
        --exclude='__pycache__' \
        .) | (cd "$DST_DIR" && tar -xf -)
fi

echo "[OK] Skill files copied"

# -------------------------------------------
# 4. Verify
# -------------------------------------------
if [ ! -f "$DST_DIR/skills/$SKILL_NAME/SKILL.md" ]; then
    echo "[!!] SKILL.md not found at expected location. Install failed."
    exit 1
fi

SCRIPT="$DST_DIR/skills/$SKILL_NAME/scripts/analyze_ramp.py"
if [ ! -f "$SCRIPT" ]; then
    echo "[!!] analyze_ramp.py not found. Install failed."
    exit 1
fi

echo "[OK] SKILL.md in place"

# Smoke test: --help should exit 0 and print the CLI summary
if uv run "$SCRIPT" --help >/dev/null 2>&1; then
    echo "[OK] Script runs (uv run --help succeeded)"
else
    echo "[!!] uv run --help failed — check your uv install"
    exit 1
fi

echo ""
echo "============================================"
echo "  Installation complete!"
echo "============================================"
echo ""
echo "Open Claude Code and say one of:"
echo ""
echo "  \"Analyze my HRV ramp test\""
echo "  \"Compute DFA α1 zones from this morning's recording\""
echo ""
echo "Default DB path: ~/Downloads/DB.sqlite"
