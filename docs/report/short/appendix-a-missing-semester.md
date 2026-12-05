# Appendix A. The Missing Semester in CIM

*Owner: Muhammad Fasih Ud Din drafts; Muhammad Hamza Farooq adds his side.*

The FoS committee requires self-study of MIT's "The Missing Semester of Your CS Education" [10], applied in the project and shown at the presentation. The table maps the nine lectures of its 2026 edition to the repository.

| # | Lecture | Where CIM applies it |
|---|---|---|
| 1 | The shell | Every lab and demo step is a re-runnable script (`scripts/lab/lab.sh`, `check_lab.sh`, the demo beats) |
| 2 | Command-line environment | `cim status` exit codes 0/1/2; `--json` piped to `jq`; SIGTERM then SIGKILL in `cim watch`; an SSH tunnel to the lab dashboard |
| 3 | Development environment and tools | `ruff` and `mypy` on every change; AI assistants under written rules |
| 4 | Debugging and profiling | `strace` is the skills collector itself; proxy and tracing overhead measured |
| 5 | Version control and Git | Short task branches, stacked pull requests, review, `CODEOWNERS`, two remotes |
| 6 | Packaging and shipping code | `uv.lock`; HexStrike and images pinned; cloud-init VMs; systemd user units |
| 7 | Agentic coding | The risk CIM watches: agents run code they did not write; we build with agents too, every change reviewed |
| 8 | Beyond the code | Written reviews, decision records, a status snapshot, an action log |
| 9 | Code quality | `ruff`, `mypy`, 540 tests, 90 % coverage, pre-commit with `gitleaks`, CI on every push |
Widths: 5 27 68
Table: The Missing Semester (2026) applied in CIM

Shown live at the presentation, in about two minutes: `strace -f` on a corpus helper (the calls CIM records), `cim status` with its exit code and `cim events --json` into `jq`, the supervised `cim-watch` service on the lab's monitored host, and the latest pull request with its green CI checks.
