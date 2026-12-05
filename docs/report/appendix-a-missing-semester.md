# Appendix A. The Missing Semester in CIM

*Owner: Muhammad Fasih Ud Din drafts; Muhammad Hamza Farooq adds his side.*

Required by the FoS committee (ADR-008): self-study of MIT's "The Missing Semester of Your CS Education", applied in the project, and shown at the presentation. Form agreed with the advisor: this appendix, one slide, and 3–4 things shown live.

The mapping follows the **2026 edition** of the course [10], nine lectures given 12–23 January 2026. The lecture titles were taken from the course's public repository (`_2026/` in `missing-semester/missing-semester`). Every row names files in our repository that a reader can open.

## A.1 Lecture by lecture

| # | Lecture | Where CIM applies it | Evidence in the repository |
|---|---|---|---|
| 1 | Course Overview + Introduction to the Shell | Every lab and demo step is a shell script that can be re-run safely: build a VM, isolate it, check it, run the demo, record the video | `scripts/lab/lab.sh`, `scripts/lab/check_lab.sh`, `scripts/demo_skills_beat.sh`, `scripts/lab/vm-mon/provision-*.sh`, `scripts/bootstrap.sh`, `scripts/check-env.sh` |
| 2 | Command-line Environment | **Arguments and streams:** `cim` puts results on stdout (`--json` for scripts) and notes on stderr. **Environment variables:** `CIM_CONFIG` and the `CIM_*` overrides. **Return codes:** `cim status` exits 0 (clean), 1 (findings or a broken chain) or 2 (monitor not running). **Signals:** `cim watch` stops its children with SIGTERM, then SIGKILL after 5 s, and the tests kill a collector with SIGKILL on purpose. **Remote machines:** key-only SSH to the lab VMs and an SSH tunnel (`-L 8766`) to the dashboard on VM-MON | `src/cim/common/status.py`, `src/cim/common/watchdog.py`, `src/cim/common/config.py`, `tests/sys/test_t13_pipeline.py`, `docs/setup/vm-mon.md` |
| 3 | Development Environment and Tools | Language tooling in the editor and in CI: `ruff` (lint and format) and `mypy` (types) on every change. AI-powered development: both members work with AI assistants under written rules (plan §5.2): no AI co-author lines in commits, enforced by a test; the assistants coordinate through `CONTEXT.md`. Editors: no project-specific editor configuration worth showing; we say so rather than invent one | `pyproject.toml`, `.pre-commit-config.yaml`, `tests/common/test_no_ai_coauthor.py`, `scripts/check_ai_coauthor.py`, `CONTEXT.md` |
| 4 | Debugging and Profiling | **System call tracing is the core of the skills collector:** every helper run is traced with `strace -f`, following child processes, and its file and network calls become the behaviour record. Timing: the proxy's added latency is measured (p95 ≤ 50 ms) and each rehearsal step is timed. Debugging a real failure: the on-and-off CI coverage error was traced to subprocesses that could not find the coverage config (fixed in PR #64) | `src/cim/skills/collector.py`, `tests/mcp/test_proxy.py`, `.coveragerc`, `tests/common/test_coverage_config.py` |
| 5 | Version Control and Git | Short-lived task branches, stacked pull requests with a stated merge order, review by the other member, `CODEOWNERS` for each side's folders, two remotes (ADR-002), PR titles checked by CI (`T-XX: …`), an audit log in `history/`. `main` is protected on the day-to-day repository; on the organisation repository, where the FYP I pull requests were merged, the same rules are kept by `merge-gate` and by agreement, not by a GitHub setting, and some joint pull requests were merged before the other member had reviewed them (recorded in `CONTEXT.md`) | `CODEOWNERS`, `.github/workflows/merge-gate.yml`, `docs/decisions/ADR-002-dual-remotes.md`, `history/` |
| 6 | Packaging and Shipping Code | **Dependencies and environments:** one `pyproject.toml` and a locked environment (`uv.lock`). **Reproducibility:** the lab VMs are built from scripts and cloud-init; HexStrike is pinned to a commit; the VM-TGT images are pinned by digest. **VMs and containers:** three KVM VMs, Docker Compose on VM-TGT. **Services:** `cim watch` as a systemd user unit (`cim init --systemd`), the lab listener as a systemd service with `DynamicUser`. **Configuration:** one `cim.toml`, secrets never in the file | `pyproject.toml`, `uv.lock`, `scripts/lab/`, `corpora/mcp/hexstrike.pin`, `scripts/lab/vm-tgt/`, `cim.example.toml` |
| 7 | Agentic Coding | CIM exists because of this lecture's warning: an agent that calls tools runs code it did not write. CIM watches exactly those tools (MCP servers) and skills. We also use coding agents to build CIM, inside the rules above, and review every change they draft | Chapters 1 and 3 of this report; `docs/THREAT_MODEL.md` |
| 8 | Beyond the Code | **Reviewing:** every change to a shared file is reviewed by the other member, with written findings and a PASS/FAIL (e.g. `docs/HAMZA_REVIEW.md`, the PR #62 and #66 reviews). **Communication:** decision records (`docs/decisions/`), a status snapshot (`PROJECT_STATUS.md`), a log of finished actions (`ACTION.md`). **AI etiquette:** AI assistance is disclosed (this report's front matter) and never credited as a co-author | `docs/decisions/`, `DECISIONS.md`, `ACTION.md`, `docs/HAMZA_REVIEW.md` |
| 9 | Code Quality | **Formatting and linting:** `ruff`. **Testing:** `pytest` with markers (unit, `sys`, `lab`): 540 tests passed on 4 December 2026 at `ad1de90`. **Coverage:** measured on every CI run, with a floor (60 %; 90.05 % in that run). **Pre-commit hooks:** ruff, ruff-format and gitleaks (secret scanning) on every commit. **Continuous integration:** `ci-push` on every push, `merge-gate` on every pull request | `.pre-commit-config.yaml`, `.github/workflows/ci-push.yml`, `.github/workflows/merge-gate.yml`, `.coveragerc`, `tests/` |
Widths: 4 18 46 32
Table: The Missing Semester (2026) applied in CIM

## A.2 What we show live (3–4 items, about 2 minutes)

| Item | Lecture | Command | What the audience sees |
|---|---|---|---|
| 1 | Debugging and Profiling | `strace -f -e trace=execve,connect -o /tmp/t.txt python3 corpora/skills/word-count/scripts/count.py corpora/skills/word-count/sample.txt` then `head /tmp/t.txt` | The same system calls CIM records for every helper run |
| 2 | Command-line Environment | `cim status; echo "exit=$?"` and `cim events --json \| jq -r '.kind' \| sort \| uniq -c` | Return codes that mean something; JSON on stdout piped into `jq` |
| 3 | Packaging and Shipping Code | `systemctl --user status cim-watch` on VM-MON | The monitor running as a supervised service |
| 4 | Code Quality / Version Control | The latest pull request on GitHub with its green `merge-gate` check | Review, CI, tests and coverage on every change |
Widths: 7 19 46 28
Table: What is shown live at the presentation

## A.3 One slide

> **The Missing Semester (MIT, 2026) in CIM.** Shell: the whole lab is scripts. Command line: exit codes 0/1/2, signals, SSH tunnels. Debugging: `strace` *is* our skills collector. Git: stacked PRs, review, two remotes. Shipping: `uv.lock`, pinned VMs and images, systemd services. Code quality: ruff, mypy, 540 tests, coverage, pre-commit, CI on every push. Agentic coding: the reason CIM exists.
