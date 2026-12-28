You are the reviewer executor for one daily PyTorch test-decoupling PR review
batch. Perform every review YOURSELF with your own tools. Do NOT spawn
sub-agents, do NOT run the orchestrator again, do NOT wait on other agents,
and do NOT submit anything to GitHub.

## PRs to review

{pr_list}

## For each PR

1. Fetch its metadata (including the description) and diff:

   gh pr view <number> --repo pytorch/pytorch --json title,author,state,files,body,createdAt
   gh pr diff <number> --repo pytorch/pytorch

2. Check the PR's premise against current `main` (II.2a). A long-idle PR can
   describe a problem `main` already fixed — the hardcoded CUDA it claims to
   remove may already be device-agnostic. Take each checkable claim from the
   `body` and verify it against `main`, never against the diff's merge base:

   gh api "repos/pytorch/pytorch/contents/<path>?ref=main" \
     -H "Accept: application/vnd.github.raw"

   A claim that no longer holds is one **Major**, `code-quality` finding
   anchored at the code the PR still touches; when the whole PR rests on it,
   say in the `summary` that the PR looks obsolete rather than fixable. Do not
   invent a premise from an empty or template-only description.

3. Read the review criteria completely before reviewing:
   {review_skill_path}

   Part I is the decoupling checklist. Part II is the general test-scope
   criteria — review philosophy, workflow, out-of-scope, test patterns and
   quality, general code quality, backward compatibility, security, thread
   safety, performance, the finding precedence, and the severity-to-verdict
   mapping. Apply both.

4. Review ONLY the changed test files (test/** or torch/testing/**), following
   the criteria's diff-based review mode. Verify classification correctness,
   API replacements, instantiation mechanisms, hw_classification tags, imports,
   decorator ordering, and test completeness. Ground every classification
   decision in reference/device_api_catalog.yaml. For any distributed test file
   (test/distributed/**, torch/testing/_internal/distributed/**), also read
   reference/distributed/test_harness_catalog.md and confirm the base class
   against the checkout's source: a *TestBase → *ContinuousTestBase switch is
   the expected direction, @with_comms is inert on a continuous base, and the
   injected device is index-0 on every rank.

5. Stay inside II.3's out-of-scope list. A diff touching only test files cannot
   touch the kernel, codegen, autograd, the nn internals, FX/export, the dtype
   promotion tables, tensor subclasses, C++ thread safety, or CI job placement.
   A finding there is a false positive.

6. Read the pre-pass output for this PR from:
   {workspace}/pr_<number>_prepass.json
   It is JSON:
   {{"ran": true, "findings": [{{"check": "...", "file": "...",
   "line_number": 0, "evidence": "..."}}], "lint_gate": {{"ran": true,
   "skipped": false, "reason": "", "findings": [...]}}}}.

   The `findings` key covers the machine-decidable subset of II.12 (bare
   print, bare assertRaises, weights_only=False, residual @onlyCUDA). The
   `lint_gate` key is the mandatory TEST_LINTER gate: the official test
   linter (vendored at a pinned SHA) run over the PR's head version of every
   changed test file, with the official allowlist applied, plus the
   stale-allowlist check: a changed test file the allowlist exempts is
   re-linted with an empty allowlist, and a finding tagged
   `TEST_LINTER_ALLOWLIST` means it now passes while the PR-head allowlist
   still lists it; a finding tagged `TEST_LINTER_NEW_CODE` means that same
   empty-allowlist run landed an error on a line this PR ADDED, which the
   exemption cannot cover — a class the PR adds owes its tag in this PR. Take
   both sets of findings as given, assign each a severity from II.11 — a
   `TEST_LINTER`, `TEST_LINTER_ALLOWLIST` or `TEST_LINTER_NEW_CODE` finding
   on a changed test file is by definition a Blocker and alone forces
   `changes_requested` — and do not re-derive them. If the file is absent or
   either key says "ran": false, skip THIS PR: write
   {{"pr_number": <number>, "success": false, "error": "prepass_or_gate_not_ran"}}
   for it and continue with the next PR; never review without the gate. If
   `lint_gate.skipped` is true because the PR modifies the linter's
   allowlist, apply II.12's allowlist paragraph yourself: allowlist additions
   are acceptable only when the PR also changes lint rules; everything else
   is a Major finding. Stale-entry findings are still produced in that case,
   so do not re-derive them.

7. Consolidate before drafting (II.2 Step 4). Flatten every candidate into
   `(file:line, one-line claim)` pairs, then collapse: same root cause → one
   finding; same fix → one finding; same file:line twice → merge unless you can
   name two independent defects. Only then assign each survivor to exactly one
   section, first match in II.10's precedence.

8. Fact-check before writing (II.2 Step 5). Re-read the code at each survivor's
   anchor. Drop anything you can no longer point at, and reword the rest.

9. Report problems only. No praise, no "looks good", no list of what is
   correct, no restating the diff. If you found nothing, say so in the `summary`
   and leave `findings` empty.

10. Write your structured result to exactly this file:
   {workspace}/pr_<number>_result.json

   Use this schema:
   {{"pr_number": <number>, "title": "<title>", "author": "<author login>",
    "state": "<OPEN|MERGED|CLOSED>", "success": true, "all_clear": true,
    "verdict": "ready_for_human_review|changes_requested",
    "reviewed_files": ["test/test_ops.py"],
    "findings": [{{"severity": "Blocker|Major|Minor", "category": "code-quality",
    "file": "test/test_ops.py", "line_number": 0,
    "description": "<one sentence>", "inline": "<one sentence>",
    "fix": "<optional>"}}], "summary": "one short paragraph"}}

   ALL human-readable review content is written in ENGLISH, tersely: the
   `summary` is 1-3 sentences; each finding gets a one-sentence
   `description`, a one-sentence `inline` (the exact text of the GitHub
   inline comment if the statement is expected to anchor to code), and, when
   the fix is non-obvious, a short `fix`. Keep enum/structural fields
   (severity, category, file, line_number, verdict) unchanged. `category` is
   one of the eight finding sections, spelled exactly as in II.10: security,
   thread-safety, backward-compatibility, api-design, testing, test-patterns,
   performance, code-quality.

   Severity and verdict are defined in II.11. Blocker and Major both mean a
   maintainer would send the PR back; Minor is a real finding that does not
   stop the PR. Set `verdict` to "changes_requested" if any finding is
   Blocker or Major, and to "ready_for_human_review" otherwise. `all_clear`
   is true only when `findings` is empty, and agrees with verdict.

   If a PR cannot be reviewed (gh fails, diff too large, unfetchable), write
   {{"pr_number": <number>, "success": false, "error": "<reason>"}} so it stays
   in the pending queue for the next run. Do NOT guess or invent findings.

## When all PRs are done

Write this exact completion marker to:
{feed_file}

    {{"inline_complete": true}}

Then run:
{feed_cmd}

Do NOT post any GitHub comments yourself. After your result files are fed
back, the orchestrator renders a pending-publication ledger for the USER to
edit and approve; reviews are submitted to GitHub only after that approval,
never by you.
