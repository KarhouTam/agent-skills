# Fundamentals Cheatsheet

Starting-point "bedrock" for engineering reasoning. Numbers are orders of magnitude and hardware-dependent: use them to rule options in or out, then measure on the actual system.

Contents:
1. Latency orders of magnitude
2. Laws and bounds
3. Common trade-off axes
4. Reasoning and debugging tools
5. Sources worth citing

---

## 1. Latency orders of magnitude

| Operation | Rough magnitude |
|---|---|
| CPU register / L1 cache access | ~1 ns |
| Main memory (DRAM) access | ~100 ns |
| NVMe SSD random read | ~10-100 microseconds |
| Round trip within one datacenter | ~0.1-1 ms |
| Spinning disk seek | ~5-10 ms |
| Round trip across a continent or ocean | ~50-150 ms |

Light in optical fiber travels at roughly 2 x 10^8 m/s, about 5 microseconds per km one way. New York to London is around 5,500 km, so the round trip cannot be much below ~55 ms regardless of software. Use this kind of arithmetic to separate what engineering can improve from what physics forbids.

---

## 2. Laws and bounds

- **Little's law**: L = lambda x W (average items in a system = arrival rate x average time in system). Use it to size pools, queues, and concurrency.
- **Amdahl's law**: speedup = 1 / ((1 - p) + p / s), where p is the parallelizable fraction and s the speedup of that part. The serial fraction caps total gain.
- **Queueing intuition**: in a simple single-server queue, average time in system is 1 / (mu - lambda). Latency grows sharply as utilization approaches 100%, so "average CPU 90%" often means bad tail latency.
- **Pigeonhole principle**: more items than slots guarantees a collision (hashing, ID spaces, checksums).
- **Comparison sorting lower bound**: any comparison-based sort needs Omega(n log n) comparisons in the worst case.
- **CAP theorem** (Gilbert and Lynch's proof of Brewer's conjecture): during a network partition, a replicated system must give up either consistency or availability.
- **Roofline model**: attainable performance = min(peak compute, memory bandwidth x arithmetic intensity). Decides whether a kernel or workload is compute-bound or memory-bound before any tuning.
- **Information-theoretic limits**: data cannot be losslessly compressed below its entropy; this bounds what compression can promise.
- **Conservation thinking**: every byte, millisecond, and dollar has to go somewhere. Account for where.

---

## 3. Common trade-off axes

- Latency vs throughput (batching raises throughput and adds delay)
- Consistency vs availability under partition; consistency vs latency otherwise
- Space vs time (caches, indexes, precomputation)
- Read amplification vs write amplification (B-tree vs LSM-tree)
- Coupling vs duplication
- Flexibility vs simplicity; generality vs performance
- Build cost vs operate cost vs change cost
- Reversible vs irreversible decisions (reversible ones deserve less deliberation)

---

## 4. Reasoning and debugging tools

- **Fermi estimation**: decompose into bounded factors, multiply ranges.
- **Inversion and pre-mortem**: ask how it fails before asking how it succeeds.
- **Chesterton's fence**: understand why a rule or practice exists before removing it.
- **Differential diagnosis**: list candidate causes, pick tests that separate them.
- **Bisection**: halve the search space (commits, config, data, time windows) until the first bad point is found.
- **Scientific debugging**: hypothesis, prediction, experiment, conclusion; refine until the mechanism is explained.
- **Steelmanning**: state the strongest version of the opposing option before rejecting it.
- **Five whys**: useful for chasing causes, but stop at a cause you can act on and beware of single-cause stories.

---

## 5. Sources worth citing

Cite a source only when it actually supports the specific claim, and prefer the primary spec or measurement.

- Polya, *How to Solve It* (1945): problem decomposition heuristics
- Zeller, *Why Programs Fail*: systematic, hypothesis-driven debugging
- Kleppmann, *Designing Data-Intensive Applications* (2017): storage engines, replication, consistency, trade-offs
- Little (1961), "A Proof for the Queuing Formula: L = lambda W"
- Amdahl (1967), "Validity of the single processor approach to achieving large scale computing capabilities"
- Gilbert and Lynch (2002), "Brewer's conjecture and the feasibility of consistent, available, partition-tolerant web services"
- Williams, Waterman, and Patterson (2009), "Roofline: an insightful visual performance model for multicore architectures"
- Chesterton, *The Thing* (1929): origin of the "fence" parable
- Aristotle, *Posterior Analytics* and *Metaphysics*: classical origin of "first principles"