# OpenViking Integration (triaging-pytorch-issues)

Complements — never replaces — the Step 6 local report file.

## Before Sweeping (Step 0)
You may search `viking://~/resources/triage/pytorch/` for prior triage reports to spot issues that were already investigated or dropped earlier, and for durable target/module notes when local `target.md` is absent.

## After Writing the Report (Step 6)
Mirror the finished report to `viking://~/resources/triage/pytorch/pytorch-triage-<target-slug>-<YYYY-MM-DD>.md` via `write(mode="replace")`.

## Hard Boundary
**Never carry forward mutable facts from OpenViking.** Every run must still re-derive machine probes (Step 1), live label validation (Step 0), duplicate-PR keyword sweeps (Step 4), and `$REF` staleness verdicts (Step 5) from the live environment.
