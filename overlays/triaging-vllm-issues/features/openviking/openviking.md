# OpenViking Integration (triaging-vllm-issues)

## Before Sweeping
You may search `viking://~/resources/triage/vllm/` for prior triage reports to recognize issues that were already investigated earlier.

## After Completing the Report
Mirror the finished triage report to `viking://~/resources/triage/vllm/vllm-triage-<YYYY-MM-DD>.md` via `write(mode="replace")`.

## Hard Boundary
**Never carry forward mutable facts from OpenViking.** Every run must still re-derive hardware and build probes (Step 1), duplicate-PR keyword sweeps (Step 5), and live checkout staleness checks (Step 6).
