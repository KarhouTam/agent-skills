# Scenario Playbooks

Contents:
1. Education and explanation
2. System design
3. Complex debugging
4. Technology selection
5. Estimation and everything else

Each playbook has the same parts: goal, procedure, pitfalls, and a short worked example. The examples are deliberately compact; real answers should be sized by the depth guidance in SKILL.md.

---

## 1. Education and explanation

**Goal:** the learner can re-derive the idea, not just repeat it.

**Procedure**
1. Find the learner's starting point (their question, level, and vocabulary). If unclear, assume a capable newcomer and say so.
2. Ask what problem made this concept necessary. A concept explained without its motivating problem is a fact to memorize.
3. List the primitives the explanation depends on, in dependency order. Drop any the learner already has; define any they lack *before* the concept that uses them.
4. Derive forward: each step should follow from the previous one, and the learner should be able to see why it was forced.
5. Anchor with one concrete example using small, checkable numbers.
6. Close with the common misconception (often an unexamined assumption) and one question the learner can use to test themselves.

**Pitfalls**
- Naming the concept before building it (jargon first, meaning later).
- Analogies that replace the mechanism rather than illuminate it. Use an analogy as scaffolding, then say where it breaks.
- Skipping a "obvious" step that is exactly where the learner is stuck.

**Mini-example: "Why is hash map lookup O(1)?"**
- Problem: find a value by key without scanning everything.
- Primitive: array indexing is O(1) because address = base + index x element size.
- Derivation: turn the key into an integer index with a hash function, then index the array. Because many keys map to fewer slots, collisions are unavoidable (pigeonhole). Handle them by chaining or probing. Resize to keep the load factor bounded, so the expected chain length stays constant. Result: expected O(1), worst case O(n).
- Misconception to address: "hashing makes lookups instant" - the bound depends on a good distribution and on resizing.

---

## 2. System design

**Goal:** an architecture whose every component exists because a requirement or physical limit demands it.

**Procedure**
1. State requirements as numbers: request rate, data size and growth, latency targets (percentiles), durability, consistency needs, availability target, budget, team size. Mark guesses as guesses.
2. Do the back-of-envelope math: storage per year, peak QPS, bandwidth, working-set size vs memory. Identify the **bottleneck resource** (CPU, memory, disk IOPS, network, a single writer, a human process).
3. Note the hard limits that apply: network round trips, speed of light between regions, disk and memory speed, consistency trade-offs under partition.
4. Derive components from *needed properties*. Ask "what property do I need?" (durable buffer, fan-out, ordered log, cache with TTL, search index) before "what product provides it?".
5. Walk the failure modes: what happens when each component, network link, or dependency fails or slows down? What invariants must survive?
6. Only now compare to known patterns and reference architectures. Explain any divergence.
7. Record assumptions and the scale or requirement changes that would force a redesign ("revisit when").

**Pitfalls**
- Starting from a boxes-and-arrows template and justifying it afterward.
- Designing for a scale that is 1000x beyond the stated requirements.
- Forgetting that operations (deploys, on-call, migrations) are part of the system.

**Mini-example: "Do I need a message queue to send a welcome email after signup?"**
- Fundamentals: the signup request has a latency budget; the email provider call is slow and can fail; emails must not be lost if the process crashes; expected volume is, say, tens per second.
- Derived need: a durable, retryable buffer that decouples the request from the send. That is a *property*, not a product.
- A database table plus a worker (an outbox pattern) provides it at this volume with no new infrastructure. A dedicated broker is not forced by the numbers.
- Revisit when: volume reaches thousands per second, several independent consumers need the same events, or ordering/replay requirements appear.

---

## 3. Complex debugging

**Goal:** identify the mechanism that produces the failure, then fix it, rather than patching symptoms.

**Procedure**
1. Write down expected vs actual behavior precisely. Separate **observations** (facts: logs, timings, outputs) from **inferences** (stories about causes).
2. State the invariants that should hold ("this value is never negative", "each request is handled once") and find the earliest point where one is violated. Bisect over code, data, time, commits, or configuration to locate that point.
3. Generate several hypotheses. Rank them by likelihood and by cost to test. Keep a short ledger: hypothesis, evidence for, evidence against, next experiment.
4. Design experiments that **discriminate**: each should have outcomes that differ depending on which hypothesis is true. Make a prediction before running it.
5. Distrust "it can't be X". Anything not directly verified is an assumption; the bug usually lives in the one you skipped.
6. Reduce to a minimal reproduction. If it cannot be reproduced, find what differs between failing and passing runs.
7. Explain the failure down to the mechanism (why this input, why this timing, why only here). If you cannot explain it, you have not fixed it.
8. Verify the fix by predicting what should change and what should not, and by confirming the original failure no longer occurs.

**Pitfalls**
- Changing several things at once, which destroys the experiment.
- Stopping at the first plausible cause (confirmation bias) without a falsifying test.
- Treating a workaround that makes the symptom vanish as a root-cause fix.

**Mini-example: "API p99 latency spikes roughly every 60 seconds."**
- Observation: periodic, ~60 s, otherwise flat. Periodicity points to a timer-driven mechanism: cron job, cache TTL expiry, GC cycle, connection or credential refresh.
- Discriminating experiment: align spike timestamps with GC logs, cron schedules, and cache expiry times. Then change one candidate (shorten the cache TTL to 30 s) and predict: if the spike period moves to 30 s, the cache is implicated; if not, eliminate it.
- Mechanism to confirm: for a cache, many keys expiring together cause a stampede of recomputation. Fix by jittering TTLs or coalescing requests, then verify the spike disappears.

---

## 4. Technology selection

**Goal:** a choice that follows from the job, the constraints, and what each option is fundamentally built to do.

**Procedure**
1. Define the job to be done and the non-negotiables (compliance, hosting, budget, existing stack, team skills, deadline).
2. Characterize the workload: data model, access patterns (point lookups, range scans, aggregations, joins), read/write ratio, size, growth, consistency and latency needs.
3. For each candidate, state the **core mechanism and what it optimizes** (for example, B-tree: efficient reads and in-place updates; LSM-tree: fast sequential writes at the cost of compaction and read/write amplification). Judge by mechanism, not marketing or popularity.
4. Derive weighted criteria from steps 1-2. Score candidates against *those* criteria; discard criteria that exist only because they are fashionable.
5. Include the boring baseline ("keep what we have", "use the standard library", "a single Postgres instance") as an explicit candidate.
6. Weigh reversibility and cost of being wrong. Prefer the option that is cheap to back out of when uncertainty is high.
7. If one uncertain claim decides the outcome, settle it with a small spike or benchmark on realistic data rather than debate.
8. Record the decision, the assumptions behind it, and the triggers that would reopen it.

**Pitfalls**
- Choosing for a hypothetical future scale instead of the measured present plus a plausible growth range.
- Comparing feature checklists rather than fit to the workload.
- Ignoring operational burden and team familiarity, which often dominate.

**Mini-example: "Postgres or DynamoDB for an orders service?"**
- Workload: lookups by order id and by user, occasional ad-hoc reporting, transactional updates across order and inventory, writes in the tens per second.
- Mechanisms: Postgres offers relational queries and multi-row transactions on a single node; DynamoDB offers horizontally partitioned key-value access with predictable latency, with queries designed around access patterns up front.
- Derivation: the stated volume is far below what a single well-provisioned relational node handles, and the need for transactions and ad-hoc queries favors Postgres.
- Revisit when: write volume or multi-region active-active requirements outgrow a single primary, or the access patterns become purely key-based at very large scale.

---

## 5. Estimation and everything else

For estimation, strategy, process design, code review, or career and product decisions:

1. Define the quantity or decision precisely.
2. Break it into factors you can bound (a Fermi decomposition: population x fraction x frequency x size).
3. Give each factor a range, multiply the low and high ends, and report the resulting range.
4. Identify which factor dominates the uncertainty and spend effort there.
5. Sanity-check against a known reference point.
6. State the assumptions and what evidence would move the estimate.

For decisions, add an **inversion** pass: "What would make this fail?" and a **pre-mortem**: assume it failed a year from now and write down why.