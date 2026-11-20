#!/usr/bin/env bash
# Rebuild deck, validate, and render PNGs via PowerPoint.  Usage: bash rebuild.sh
set -e
cd "$(dirname "$0")"
export PPTX_SKILL="${PPTX_SKILL:-C:/Users/prati/.claude/skills/synced/23ee35c8-a461-4b78-9f84-ebffe0164c6b_b38e6f09-1c07-4e0c-92fe-18a61944573a/pptx}"
NODE_PATH="$(pwd -W)/node_modules" node build.js
../.venv/Scripts/python "$PPTX_SKILL/scripts/office/validate.py" browser-automation.pptx | tail -1
mkdir -p render
powershell.exe -NoProfile -ExecutionPolicy Bypass -File render.ps1 "$(cygpath -w "$PWD/browser-automation.pptx")" "$(cygpath -w "$PWD/render")"
