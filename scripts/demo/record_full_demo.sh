#!/usr/bin/env bash
# Record the whole FYP I demo on the lab as one video (C6): both sides, live, one store.
#
#   scripts/demo/record_full_demo.sh [--out FILE.mp4] [--keep DIR]
#   (default output: ~/Videos/cim/CIM_FYP1_demo_<date>.mp4; --keep keeps the raw recording)
#
# Runs on VM-MON, from this laptop, in the order of the stage demo: the skills beat
# (scripts/demo_skills_beat.sh) and the live HexStrike beats (scripts/lab/vm-mon/live-hexstrike.sh
# c2 / c4 / c3) take turns and write into ONE store, so one dashboard shows both sides. The
# terminal is recorded in a pseudo-terminal (real timings, colours); headless Firefox takes
# screenshots of VM-MON's dashboard through an SSH tunnel; scripts/demo/render_beat_video.py
# --pack full turns it all into an MP4 with caption cards.
#
# Needs: the lab up (scripts/lab/check_lab.sh), CIM on VM-MON at a commit with --db / STORE
# support, the lab SSH key, firefox, ffmpeg, uv. Resets the demo workspaces ~cim/demo and
# ~cim/demo-live on VM-MON; the operator's own store is not touched. The video is never committed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="$HOME/Videos/cim/CIM_FYP1_demo_$(date +%F).mp4"  # never in the repo: no media in git
KEEP=""
while (($#)); do
  case "$1" in
    -h | --help) sed -n '2,17p' "$0"; exit 0 ;;
    --out) OUT="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    --drive) shift; break ;;  # internal: the part that runs inside the recorder
    *) echo "record: unknown argument $1" >&2; exit 2 ;;
  esac
done

VM=cim@10.10.10.10
PORT=8766
SKILLS="cd ~/cim && TERM=xterm-256color scripts/demo_skills_beat.sh --work ~/demo --listener 10.10.10.30:9000 --origin vm-mon"
LIVE="cd ~ && STORE=\$HOME/demo/store.sqlite WORK=\$HOME/demo-live bash cim/scripts/lab/vm-mon/live-hexstrike.sh"
SSH=(ssh -q -i "$HOME/.ssh/cim_lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes
     -o UserKnownHostsFile="$HOME/.cache/cim-lab/known_hosts" -o ConnectTimeout=5)

marker() { printf '\033]777;cim:%s\007' "$1"; }  # invisible; the renderer cuts the video here

shot() { # shot NAME: a screenshot of VM-MON's dashboard, and its data for the captions
  local dir="$WORK/shots"
  mkdir -p "$dir"
  firefox --headless --no-remote --profile "$WORK/firefox" --window-size=1600,2600 \
    --screenshot "$dir/$1.png" "http://127.0.0.1:$PORT/" >/dev/null 2>&1
  curl -s -m 10 "http://127.0.0.1:$PORT/api/board" >"$dir/$1.json" || true
  marker "shot:$1"
}

prompt() { printf '\033[1;36mcim@vm-mon:~$\033[0m %s\n' "$1"; sleep 1; }

skills() { # skills STEP...: the skills beat's steps
  prompt "cim/scripts/demo_skills_beat.sh $*"
  "${SSH[@]}" -t "$VM" "$SKILLS --no-pause $*" || true
}

live() { # live STEP: one live HexStrike step into the same store
  prompt "STORE=demo/store.sqlite cim/scripts/lab/vm-mon/live-hexstrike.sh $1"
  "${SSH[@]}" -t "$VM" "$LIVE $1" || true
}

step() { # step ID COMMAND...: one captioned step of the video
  local id="$1"
  shift
  clear
  marker "step:$id"
  "$@"
  sleep 1
  marker "end:$id"
}

drive() {
  marker start
  step skills-inventory skills inventory watch
  shot skills-inventory
  step mcp-c2 live c2
  step skills-warmup skills warmup
  shot skills-warmup
  step mcp-c4 live c4
  step skills-tamper skills tamper
  step skills-a3 a3_with_listener
  shot skills-a3
  step mcp-c3 live c3
  step skills-a4 skills a4
  step status skills status
  shot status
  marker stop
}

a3_with_listener() {
  skills a3
  printf '\n\033[1;36mlabadmin@listener$\033[0m sudo tail -1 /var/log/cim-listener/connections.jsonl\n'
  "$REPO/scripts/lab/lab.sh" listener ssh labadmin \
    'sudo tail -1 /var/log/cim-listener/connections.jsonl' | fold -w 118
}

if [[ "${1:-}" == run ]]; then
  WORK="$2"
  drive
  exit 0
fi

WORK="${KEEP:-$(mktemp -d)}"
mkdir -p "$WORK/firefox"
echo 'user_pref("browser.shell.checkDefaultBrowser", false);' >"$WORK/firefox/user.js"
echo "record: workspace $WORK" >&2

# Off camera: fresh demo workspaces on VM-MON, and the dashboard tunnel.
"${SSH[@]}" "$VM" "$SKILLS stop" >/dev/null 2>&1 || true
"${SSH[@]}" "$VM" "rm -rf ~/demo-live && $SKILLS --no-pause reset" >"$WORK/reset.log"
"${SSH[@]}" -o ExitOnForwardFailure=yes -N -L "$PORT:127.0.0.1:$PORT" "$VM" &
TUNNEL=$!
trap 'kill $TUNNEL 2>/dev/null || true' EXIT
sleep 1

PY=(uv run --quiet --no-project --with pyte --with pillow python "$HERE/render_beat_video.py")
"${PY[@]}" --pack full record --work "$WORK" -- bash "$0" --drive run "$WORK" || true
"${SSH[@]}" "$VM" "$SKILLS stop" >/dev/null 2>&1 || true

mkdir -p "$(dirname "$OUT")"
"${PY[@]}" --pack full render --work "$WORK" --out "$OUT"
echo "record: wrote $OUT" >&2
