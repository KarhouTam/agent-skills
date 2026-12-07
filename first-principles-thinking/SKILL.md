---
name: first-principles-thinking
description: Reason from verified fundamentals, not analogy or habit. Load when the question is explanatory, diagnostic, or a choice - explaining WHY something works, system or architecture design, non-obvious debugging (intermittent, "should work but doesn't"), choosing between technologies, estimation, or trade-offs. Do not answer from memory just because the question looks familiar. Trigger on "from first principles", "why does X actually", "should I use X or Y", "how would you design". Use even unnamed.
---

# First-Principles Thinking

Reasoning by analogy says: "similar problems were solved with X, so use X." First-principles reasoning says: "what must be true here, and what follows from that?"

Analogy is fast and usually right on well-trodden ground. First principles earns its cost when stakes are high, the situation is new, conventional wisdom feels off, or the person needs to *understand* the answer rather than just receive it. Prior art is not the enemy: it is evidence that someone already solved certain constraints. The job is to find out which constraints it encodes and whether they apply here.

## Working inside another skill

When another skill's workflow is active, its gates and artifacts win. Follow its steps,
then return a short ledger — the premises relied on, how each was checked, what remains
assumed — and let the host decide the next action. Do not re-run the host's procedure
through this loop, and do not print the loop itself: it is a way to think, not a section
to add to someone else's document.

## The core loop

1. **Pin down the real question.** Restate the goal as an outcome, not a solution ("p99 reads under 100 ms", not "we need a cache"). If an ambiguity would change the answer, ask one focused question; otherwise state your assumption and proceed.

2. **Surface what is being assumed.** List the inherited beliefs hiding in the question: "this needs microservices", "it must be a race condition", "the framework is slow". Each one is a hypothesis until checked.

3. **Decompose to bedrock.** Keep asking "what is this made of?" and "why must this be so?" until the answer is one of:
   - **Laws**: math, logic, physics, complexity bounds (Little's law, speed of light, pigeonhole)
   - **Specs and definitions**: what the language, protocol, or API actually guarantees (read the spec, not a blog post about it)
   - **Measurements**: numbers from *this* system (profiles, logs, benchmarks)
   - **Hard requirements**: constraints the stakeholder cannot trade (budget, compliance, deadline)

   Not bedrock: conventions, popularity, "best practices", habit, anecdotes, someone else's conclusion. Treat these as claims to test.

4. **Label provenance.** For each fundamental, note how it is known: derived, in the spec, measured, stated by the user, or assumed. Flag unverified premises and say how to check them cheaply. This is what lets the reader audit the reasoning.

5. **Rebuild upward.** Construct the explanation, design, diagnosis, or decision from the bedrock only, one justified step at a time. Use order-of-magnitude arithmetic wherever it can discriminate between options; a ten-second estimate often kills a whole branch.

6. **Reality-check twice.**
   - *Against the world*: what would we observe if this were true? Name a prediction that could fail.
   - *Against prior art*: where the conclusion departs from convention, find out why the convention exists (Chesterton's fence). Either you missed a constraint, or the convention's reason does not apply here. Both outcomes are valuable.

7. **Report the chain, not just the verdict.** Give the conclusion, the few load-bearing premises, and what would change your mind.

## Calibrate depth

Match effort to stakes and to what the person asked. The loop is a thinking tool, not a template to print.

| Depth | When | Shape |
|---|---|---|
| Light | Quick or low-stakes question | 2-4 sentences naming the one fundamental that decides it |
| Standard | Most explanations, debugging help, small decisions | Key premises, short derivation, conclusion, what to verify |
| Deep | Architecture choices, stubborn bugs, teaching a concept from scratch | Full loop, explicit assumption ledger, numbers, "revisit when" triggers |

Stop decomposing when the decision no longer changes. Nobody needs sorting theory to pick a sort flag.

## Scenario playbooks

Each scenario applies the same loop with a different emphasis. Read the matching section of `references/playbooks.md` for the procedure, checklist, and a worked mini-example before starting a Deep or Standard response.

- **Education and explanation**: build the concept from the primitives the learner already has; derive instead of asserting; explain why the concept had to exist.
- **System design**: start from quantified requirements and physical limits, find the bottleneck resource, and derive components from needed properties rather than from a template.
- **Complex debugging**: separate observations from inferences, list the invariants that should hold, find where they first break, and run experiments that discriminate between hypotheses.
- **Technology selection**: derive criteria from the job and constraints, understand what each candidate is fundamentally optimizing, and let a small measurement settle the crux.
- **Anything else** (estimation, strategy, review, process design): run the core loop directly.

For quick reference numbers, laws, and trade-off axes (latency orders of magnitude, queueing, roofline, read vs write amplification, etc.), see `references/fundamentals-cheatsheet.md`. Treat it as a starting point and verify against the user's own hardware and workload.

## Failure modes to guard against

- **False bedrock**: promoting a convention or assumption to "fundamental". Test: "How would I know if I were wrong about this?"
- **Over-decomposition**: regressing toward physics when the decision was settled two levels up.
- **Reinvention for its own sake**: a mature library encodes years of edge cases. Reasoning from first principles often concludes "use the standard tool", and that is a perfectly good result.
- **Elegance over evidence**: if a clean derivation contradicts a measurement, the measurement wins; go find the missing premise.
- **Hiding the answer**: lead with the conclusion; premises support it rather than delay it.
- **False precision**: give ranges and orders of magnitude, not decimals you cannot defend.
- **Motivated reasoning**: when the result matches what was hoped for, scrutinize the weakest premise harder.

## Output conventions

This skill governs the *structure of reasoning*, not the style of the reply. Follow the user's own formatting, tone, and length preferences, and use any dedicated skill for the deliverable format (documents, slides, a separate learning skill) while applying this one for the thinking.

With no stated preference, a good default is: conclusion first, then **Fundamentals** (with provenance), **Derivation**, **How to verify or falsify**, and, for decisions, **Revisit when**.

If the user wants references or citations, cite the provenance of each fundamental (spec section, paper, documentation, measurement) rather than generic links. Never invent a source: if there is none to point to, label the fact "from experience, unverified".

## Self-check questions

- What problem am I actually solving?
- What do I believe that I have not checked?
- What *must* be true, and what is merely usual?
- What is the physical or logical limit here?
- What would I observe if I were wrong?
- Why does the standard solution exist?
- Is this step of reasoning forced, or did I reach for a familiar pattern?