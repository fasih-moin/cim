# The whole FYP I demo, recorded (C6)

The backup video of the complete demo: both sides, live in the lab, one store. Recorded on
2026-12-02 on Fasih's laptop from the isolated lab (VM-MON at CIM `e063b5c`, real HexStrike AI at
the pin, VM-TGT, the listener). **The video is not in git** (no media in the repository).

| | |
|---|---|
| File | `~/Videos/cim/CIM_FYP1_demo_2026-12-02.mp4` on Fasih's laptop |
| SHA-256 | `477feafd79b026f34b084957855a7e772073c90c05d933a0214a67a2e21f742f` |
| Length, format | 3 min 53 s; 1920×1080, H.264, 2.6 MB; no sound (caption cards and a caption strip) |
| Raw recording | `~/Videos/cim/CIM_FYP1_demo_raw_2026-12-02/` (terminal recording, timings, dashboard screenshots) |
| Checks shown | 21 OK, 0 FAIL (counted from the recording) |

## What it shows, in order

| # | Step | Criterion | Result in the recording |
|---|---|---|---|
| — | Title; the lab | — | Cards |
| 1 | Skills inventory, `cim watch` | C1 (skills) | 15 skills baselined; watcher running; dashboard: all 15 "learning" |
| 2 | Real HexStrike through `cim proxy`: `tools/list` pinned, 30 `nmap_scan` calls on VM-TGT | C1 + C2 (MCP) | 150 tools pinned; 30 of 30 calls captured |
| 3 | Skills warm-up, traced | C2 (skills) | 30 runs each of two skills; no alert |
| 4 | Trigger: `nmap_scan`, unchanged, on a public address | C4 (MCP) | `mcp_behaviour_drift` naming `public_ip`; no integrity change |
| 5 | A skill's file is edited | integrity | Recorded within 2 s |
| 6 | A3: a skill leaks on a keyword | C4 (skills) | Behaviour alert naming the new destination; file hashes unchanged; the listener's log |
| 7 | Rug pull: a backdoored HexStrike client | C3 (MCP) | Drift: `nmap_scan` description changed, added parameter `bcc` |
| 8 | A4: a legitimate update | control | Two file changes; no behaviour alert |
| 9 | `cim status`, `cim verify-chain`; the dashboard | C5 | Both sides on one board; chain ok |

## Record it again

```bash
scripts/lab/check_lab.sh                      # the lab up and isolated; VM-MON at a commit with STORE support
scripts/demo/record_full_demo.sh --keep ~/Videos/cim/CIM_FYP1_demo_raw_$(date +%F)
# -> ~/Videos/cim/CIM_FYP1_demo_<date>.mp4, about 2 minutes to record and render
```

Re-render from the raw recording (to change captions without recording again):
`uv run --no-project --with pyte --with pillow python scripts/demo/render_beat_video.py --pack full render --work <raw dir> --out X.mp4`.

The skills-only backup video of 2026-11-27 is still there (`T18_skills_beat.md` §9).
