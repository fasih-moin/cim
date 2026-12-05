# Appendix B. Running CIM

*Full runbooks: `docs/setup/cim-pipeline.md` (the pipeline), `docs/setup/lab.md` and `docs/setup/vm-mon.md` (the lab), `docs/demo/T18_skills_beat.md` and `docs/demo/T18_mcp_beat.md` (the demo).*

## B.1 Install and test (Linux)

```bash
git clone https://github.com/ContinuousIntegrityMonitor/Final_Year_Project.git
cd Final_Year_Project
bash scripts/bootstrap.sh          # installs the locked environment with uv
source .venv/bin/activate
pytest -m "not lab"                # unit and system tests (the lab tests need the VMs)
```

## B.2 Monitor a host

```bash
cim init --skill-root ~/skills     # write cim.toml: store, origin, skill roots
cim inventory                      # baseline every skill and every configured MCP server
cim watch &                        # supervise the watchers (or: cim init --systemd)
cim skills exec --db logs/cim-store.sqlite --root ~/skills \
    word-count -- scripts/count.py sample.txt   # a traced helper run
cim proxy --server hexstrike -- python3 hexstrike_mcp.py    # what the agent launches
cim status                         # C5: chain, collectors, inventory, findings, alerts
cim events --since 2026-12-02      # what happened, one line per record
cim verify-chain                   # recompute the hash chain
cim dashboard                      # the local status page
```

## B.3 Run the attacks and the demo

```bash
cim mcp-attack A1 --work /tmp/a1   # MCP rug pull
cim mcp-attack A2 --work /tmp/a2   # MCP trigger tool
cim skills attack A3 --work /tmp/a3   # skill exfiltration on a trigger word
cim skills attack A4 --work /tmp/a4   # legitimate update (must not alert)
uv run python scripts/demo_mcp_beat.py --no-pause all
bash scripts/demo_skills_beat.sh --no-pause
uv run python scripts/trace_overhead.py             # §8.3: what tracing costs a helper run
uv run python scripts/known_misses.py               # §8.6: the known misses, staged
scripts/lab/lab.sh vm-mon run cim benign-hexstrike.sh   # §8.2: benign session on real HexStrike
uv run python scripts/benign_replay.py --db <its store, copied from VM-MON>
```

## B.4 Build this report and the SRS

```bash
uv run --no-project --with python-docx python scripts/report/build_thesis.py [--short]
# writes docs/report/build/CIM_FYP1_Report[_Short].docx and .pdf, in the university's template
uv run --no-project --with python-docx python scripts/report/build_srs.py
# writes docs/report/build/CIM_FYP1_SRS.docx and .pdf, in the SRS template
# both need LibreOffice and its Python bridge (python3 -c 'import uno')
```
