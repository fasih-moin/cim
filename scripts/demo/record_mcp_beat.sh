#!/usr/bin/env bash
# Record the T-18 MCP beat as a backup video (C6, MCP half — stand-in path).
#
#   scripts/demo/record_mcp_beat.sh [--out FILE.mp4] [--keep DIR]
#   (default output: ~/Videos/cim/T18_mcp_beat_backup.mp4; never committed)
#
# Runs scripts/demo_mcp_beat.py on this machine (laptop or VM-MON checkout), records the
# terminal in a pseudo-terminal, then renders an MP4 with caption cards
# (scripts/demo/render_beat_video.py --pack mcp). Needs: ffmpeg, uv, pyte, pillow.
#
# HexStrike-on-VM-MON live calls stay a joint rehearsal (runbook §6); this covers the
# committed demo script + stand-in C1–C5 for the backup tape.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="$HOME/Videos/cim/T18_mcp_beat_backup.mp4"
KEEP=""
while (($#)); do
  case "$1" in
    -h | --help) sed -n '2,14p' "$0"; exit 0 ;;
    --out) OUT="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    --drive) shift; break ;;
    *) echo "record: unknown argument $1" >&2; exit 2 ;;
  esac
done

marker() { printf '\033]777;cim:%s\007' "$1"; }

drive() {
  local step
  local py
  if [[ -x "$REPO/.venv/bin/python" ]]; then
    py="$REPO/.venv/bin/python"
  elif [[ -x "$REPO/.venv/Scripts/python.exe" ]]; then
    py="$REPO/.venv/Scripts/python.exe"
  else
    py=python3
  fi
  marker start
  for step in inventory live-stdio a1 a2 status; do
    clear
    marker "step:$step"
    printf '\033[1;36mcim:~/cim$\033[0m python scripts/demo_mcp_beat.py %s\n' "$step"
    sleep 1
    (cd "$REPO" && "$py" scripts/demo_mcp_beat.py --no-pause --work "$DEMO_WORK" "$step") || true
    sleep 1
    marker "end:$step"
  done
  marker stop
}

if [[ "${1:-}" == run ]]; then
  DEMO_WORK="$2"
  drive
  exit 0
fi

WORK="${KEEP:-$(mktemp -d)}"
DEMO_WORK="${CIM_DEMO_MCP_WORK:-$HOME/.cache/cim-demo/mcp-beat-record}"
mkdir -p "$(dirname "$DEMO_WORK")"
echo "record: workspace $WORK  demo=$DEMO_WORK" >&2

# Fresh demo workspace off camera.
if [[ -x "$REPO/.venv/bin/python" ]]; then
  PY="$REPO/.venv/bin/python"
elif [[ -x "$REPO/.venv/Scripts/python.exe" ]]; then
  PY="$REPO/.venv/Scripts/python.exe"
else
  PY=python3
fi
(cd "$REPO" && "$PY" scripts/demo_mcp_beat.py --no-pause --work "$DEMO_WORK" reset) >"$WORK/reset.log"

RENDER=(uv run --quiet --no-project --with pyte --with pillow python "$HERE/render_beat_video.py")
"${RENDER[@]}" --pack mcp record --work "$WORK" -- bash "$0" --drive run "$DEMO_WORK" || true

mkdir -p "$(dirname "$OUT")"
"${RENDER[@]}" --pack mcp render --work "$WORK" --out "$OUT"
echo "record: wrote $OUT" >&2
