# Distributed test harnesses

Field knowledge for the `distributed` refactoring field. It describes how PyTorch's distributed
tests get their processes, their process group, their device, and their rank count — and what
changes when a refactor moves a class from one harness base to another.

This is **advisory reference material, not an enforced ruleset**. It exists because a
test-classification PR routinely swaps a base class (for example `DTensorTestBase` →
`MultiProcContinuousTest`), and that swap is invisible in the diff of a test body while it
silently changes how many processes run, how long the process group lives, and whether a skip
fires before or after spawning.

Every citation is `path:line` at upstream `5cda694259e`. Re-verify anchors before quoting them
in a review comment: the harness layer moves, and a stale line number reads as a fabricated claim.

## 0. Quick model

Two questions decide everything:

1. **Who owns the process set** — one fresh set per test method, or one set per class reused by
   every test in it?
2. **Who owns the process group** — the harness (once per class), a decorator (once per test), or
   the test body itself?

| family | owner of processes | owner of PG | spawn cost | state across tests |
|---|---|---|---|---|
| `MultiProcessTestCase` and friends | the subclass `setUp`, per test | the test body or a decorator | high | none |
| `MultiProcContinuousTest` and friends | the harness, per class | the harness `_init_pg`, per class | low | **leaks** |
| `MultiThreadedTestCase` and friends | threads, per test | the harness, per test, `backend="threaded"` | lowest | process-global only |

## 1. Per-test process bases (fresh address space per test)

| class | defined at | what it adds |
|---|---|---|
| `MultiProcessTestCase` | `torch/testing/_internal/common_distributed.py:830` | 1 parent + `world_size` spawned children per test; `setUp` does **not** spawn (:888-904) — the subclass calls `self._spawn_processes()`; dispatch through `join_or_run` (:855-861); no PG logic at all, only an optional `destroy_pg_upon_exit` in the child (:1048-1054) |
| `DistributedTestBase` | `common_distributed.py:1226` | spawn-on-`setUp` plus `os.environ["WORLD_SIZE"]` (:1229-1230), `backend(device)` (:1242-1243), `create_pg(...)` over a `FileStore` (:1245-1262), PG destroyed in `tearDown` (:1232-1240) |
| `DTensorTestBase` | `torch/testing/_internal/distributed/_tensor/common_dtensor.py:795` | `DTensorTestMixin` + spawn-on-`setUp` (:877-879); **no PG unless `@with_comms`** (:886-919); `init_pg` sets `torch.accelerator.set_device_index(self.rank)` (:836); `destroy_pg` barriers then destroys (:853-875) |
| `FSDPTest` | `torch/testing/_internal/common_fsdp.py:1509` | PG created inside `_run` (:1563-1568) with `backend_str(self.device_type)`, device bound at :1575-1579, barriers around the body (:1584, :1591); opts out of auto-destroy (:1529-1532) |
| `DynamoDistributedMultiProcTestCase` | `common_distributed.py:1756` | `DistributedTestBase` with `world_size = torch.accelerator.device_count()` (:1767-1769); its own docstring says prefer `MultiThreadedTestCase` (:1762-1764) |
| `ShardedTensorTestBase` | `torch/testing/_internal/distributed/_shard/sharded_tensor/__init__.py:19` | `MultiProcessTestCase` with its **own** `with_comms` (`:98`) whose defaults differ — hardcoded `backend="nccl"`, `init_rpc=True` |

Use this family when a test needs a virgin address space or a virgin process group: it asserts
`dist.is_initialized()` is false, it rebinds `NCCL_DEBUG_FILE`/backend env before NCCL init, it
stresses `reshard_after_forward=2` (per-call NCCL comms holding `/dev/shm` and NVLS multicast), or
it exhausts 8-GPU NVLS partitions.

## 2. Per-class continuous bases (workers and PG reused)

| class | defined at | what it adds |
|---|---|---|
| `MultiProcContinuousTest` | `common_distributed.py:1785` | workers spawned once per class, lazily on first `setUp` (:2033-2071); one PG per worker for the class lifetime, created by `_init_pg` (:1828-1848); tests dispatched by id over `task_queue`/`completion_queue` (:1908-1913, :2136-2138); `world_size` sentinel `-2` means device count (:2017-2020); `poison_pill` skips the rest of the class after one failure (:2132-2133, :2169) |
| `DTensorContinuousTestBase` | `common_dtensor.py:708` | the DTensor bridge: `backend_str` → `dist.get_default_backend_for_device` (:710-711), `_init_pg` that binds the device *and* skips when `world_size > device_count()` (:713-723), `build_device_mesh` via `DTensorTestMixin` (:663-664) |
| `LocalDTensorContinuousTestBase` | `common_dtensor.py:727` | local-tensor variant; fake store, no real workers (:735-758) |
| `FSDPTestContinuous` | `common_fsdp.py:1596` | `backend_str` → `DISTRIBUTED_BACKEND` (:1605-1607), `_init_pg` sets `TORCH_NCCL_DESYNC_DEBUG`, device, multi-device skip (:1613-1627), barrier + `torch._dynamo.reset()` per test (:1629-1637), sharding-prop cache cleared per test (:1647-1656) |

This is the direction upstream is moving: 60 `MultiProcContinuousTest` subclasses, 63
`DTensorContinuousTestBase`, 61 `FSDPTestContinuous` at the commit below, against 59
`MultiProcessTestCase`, 52 `DTensorTestBase`, 28 `FSDPTest`. `torch/distributed/AGENTS.md:17-19`
states the rule — prefer the continuous bases, but "retain fresh processes when isolation is
required".

## 3. Thread bases (one process, simulated collectives)

| class | defined at | what it adds |
|---|---|---|
| `MultiThreadedTestCase` | `common_distributed.py:1396` | `world_size` threads per test on the synthetic `"threaded"` backend (:1470-1520); the subclass must call `self._spawn_threads()`; per-rank fixtures belong in `perThreadSetUp`/`perThreadTearDown`, not `setUp`; collectives are simulated by `ProcessLocalGroup` (`torch/testing/_internal/distributed/multi_threaded_pg.py:447-471`), so no real transport is exercised and CI treats the class as single-GPU (`test/conftest.py:487-490`) |
| `DTensorOpTestBase` | `common_dtensor.py:922` | `MultiThreadedTestCase` with a `build_device_mesh` helper |
| `FSDPTestMultiThread` | `common_fsdp.py:1186` | `MultiThreadedTestCase` with `world_size = DEVICE_COUNT` (:1187-1189); **does not inherit `FSDPTestMixin`**, so it has no `backend_str`/`device_type`/`process_group` — subclasses read the module globals |

Use these for pure API/validation asserts that never need a real collective.

## 4. Choosing the base: decision table

| the test needs | correct base | why not the others |
|---|---|---|
| device mesh + DTensor ops, per-test fresh PG | `DTensorTestBase` + `@with_comms` per method | continuous bases create the mesh-bearing PG once, so a test that assumes a virgin PG misbehaves |
| device mesh + DTensor ops, reusable workers | `DTensorContinuousTestBase` | hand-rolling `backend_str`/`_init_pg` on `MultiProcContinuousTest` re-implements it (see §6.2) |
| FSDP / FSDP2 collectives | `FSDPTestContinuous`, else `FSDPTest` with a named isolation hazard | `FSDPTest` spawns per test and does not auto-destroy |
| FSDP API validation only | `FSDPTestMultiThread` | spinning real ranks for a pure assert is pure cost |
| no accelerator, no device mesh | `MultiThreadedTestCase` | `MultiProcContinuousTest` still needs a backend and a device |
| a PG the test builds itself with a custom backend/world_size | `DistributedTestBase` | the continuous bases own PG creation |
| raw process control, no PG | `MultiProcessTestCase` | the higher bases assume a PG |

## 5. The `device` argument in distributed tests

- `instantiate_device_type_tests` injects `device` as a **kwarg**, and the value is captured at
  import time, not per rank: `instantiate_test` binds `param_kwargs` as a default argument
  (`torch/testing/_internal/common_device_type.py:731, :746`), from the device base's
  `setUpClass` at `common_device_type.py:943` — which runs **before** `_init_pg` binds the rank.
- Therefore in a multi-process test **every rank sees the same `device`, index 0**. Using
  `device` for placement pins all ranks to GPU 0 and still passes on a single-GPU box. Only
  `torch.device(device).type` is safe; placement must come from `self.rank` / `set_device`.
- The generic class is deleted from the module namespace after instantiation
  (`common_device_type.py:1396`), so `cls.device_type` is a plain **string** on the generated
  variants and a **property** on legacy bases. Code that touches `cls.device_type` from a class
  method must tolerate both shapes — the harness itself unwraps
  (`common_distributed.py:1838-1839, :2051-2055`).
- Variants are built base-first: `type(name, (device_base, generic_class), {})`
  (`common_device_type.py:1431`). Any `device_type` / `_resolved_device_type` override written in
  the *generic* class is therefore shadowed by the device base and never runs. This is the single
  most common false "improvement" in refactoring PRs — see §6.1.
- Non-test members of the generic class are copied into the generated class's own `__dict__`
  (`common_device_type.py:1477-1481`). Only `setUpClass`/`tearDownClass` are chained
  (`:1440-1457`); a `setUp` or `tearDown` defined in the generic class body **replaces** the
  harness one, which for a spawn-on-`setUp` base silently removes `_spawn_processes()`.
- `device` is injected by keyword, and only when `inspect.signature` already advertises it
  (`common_device_type.py:728-738, :753`). `functools.wraps` is what lets a decorator such as
  `@with_comms` pass the probe and forward the kwarg; a wrapper without `**kwargs` advertises
  `device` and then fails at call time.

## 6. Rules for reviewing a base-class switch

### 6.1 Direction and disposal

- fresh → continuous (`MultiProcessTestCase`/`DTensorTestBase`/`FSDPTest` →
  `*ContinuousTest*`) is the expected direction and normally needs no justification beyond
  "workers are reusable here".
- continuous → fresh needs a **named** isolation hazard (NCCL env per test, `is_initialized()`
  assertions, NVLS exhaustion, `reshard_after_forward=2` stress). Without one, ask why.
- a hand-rolled `backend_str` + `_init_pg` pair on `MultiProcContinuousTest` duplicates
  `DTensorContinuousTestBase` (`common_dtensor.py:708-723`); the fix is to inherit the bridge, not
  to copy it a third time. Copying is tolerable only when the class genuinely is not DTensor-based
  (a plain DCP/FSDP test), and then the PR description should say so.
- a `_resolved_device_type` / `device_type` override added in the generic class is dead code —
  the variant MRO puts the device base first (`common_device_type.py:1431`), and
  `DeviceTypeTestBase._resolved_device_type` already maps privateuse1 to its backend name.
- instantiating a class also **shadows the harness `device_type` property** with the device
  base's string, so any behavior that used to derive from `world_size` disappears: for
  `DTensorTestBase` that is the "fall back to CPU when `DEVICE_COUNT < world_size`" branch
  (`common_dtensor.py:643-649`) and the `multi-device-N` skip in `init_pg` (`:811-812`).
  A class whose `world_size` exceeds the machine's device count now spawns N ranks with no
  device bound instead of running on CPU — ask for the device-count guard
  (`test/distributed/tensor/test_math_ops.py:237`).
- a `create_local_tensor_test_class` product cannot be passed to `instantiate_device_type_tests`
  while `make_wrapped` is `def wrapped(self)` (`common_dtensor.py:1227-1241`): `@wraps` makes
  `inspect.signature` report `(self, device)`, the kwarg is injected, and the call raises
  `TypeError`. Either forward `*args, **kwargs` inside `make_wrapped` or leave the derivative
  un-instantiated.

### 6.2 What actually changes for a single-test class

For a class with one test method, per-test and per-class spawning are observationally equivalent
**except**:

1. skips fire before spawning (a decorator skip runs after `setUp`, i.e. after workers exist);
2. worker failures arrive wrapped as `RuntimeError("Exception in worker process:...")` with
   `__cause__` set (`common_distributed.py:1949-1951`) instead of a pipe-shipped traceback;
3. the per-test "barrier then `destroy_process_group`" teardown (`common_dtensor.py:873-875`) is
   gone — harmless for one test, load-bearing for a class that later grows tests.

For a class with several tests, the switch also changes failure containment: one failure sets
`poison_pill` and every later test in the class is skipped (`common_distributed.py:2132-2133`).

### 6.3 Rank count

`world_size` means different things per family:

- `MultiProcessTestCase`/`MultiThreadedTestCase`: a property, snapshotted at spawn
  (`common_distributed.py:927`), default `DEFAULT_WORLD_SIZE` = 4.
- `MultiProcContinuousTest`: resolved once per class by `_get_world_size`
  (`common_distributed.py:2000-2022`), which unwraps a property via `object.__new__(cls)` and
  treats `-2` as "device count". A `world_size` property that reads instance state set in
  `__init__` breaks under that unwrap.
- `requires_world_size(n)` only stamps `func._required_world_size` and applies a device-count
  `skipUnless` (`common_distributed.py:244-267`); the count must be wired through
  `get_required_world_size(self, default)` (:270-286), which swallows every exception and falls
  back to the default.

### 6.4 Device binding

`MultiProcContinuousTest._init_pg` does **not** bind a device — it only exports
`os.environ["LOCAL_RANK"]` (`common_distributed.py:1834`). The `LOCAL_RANK` fallback in
`DeviceMesh` is gated on `not device_handle.is_initialized()`
(`torch/distributed/device_mesh.py:507-516`), and the device base's `setUpClass` already
initialised the accelerator at import (`common_device_type.py:943`), so the fallback never fires.
A continuous distributed class must therefore set its device explicitly in `_init_pg`
(`torch.accelerator.set_device_index(rank)`, or `torch.get_device_module(cls.device_type).set_device(rank)`),
and must skip before spawning when there are too few devices.

### 6.5 `@with_comms` is not a no-op you can trust

`with_comms` passes the body straight through when the class has no `init_pg`
(`common_dtensor.py:899`). `MultiProcContinuousTest` defines `_init_pg`, not `init_pg`, so:

- on a continuous class, `@with_comms` does **nothing** — keeping it is dead code (349 of 705
  occurrences sit on continuous classes today), and *adding* it to a continuous class is a
  no-op that reads like coverage;
- on `MultiProcContinuousTest` subclasses that do define `init_pg` with a different arity, it
  raises `TypeError` instead (`common_dtensor.py:903`);
- on `DTensorTestBase`, removing it removes the PG entirely (`:877-879` spawns, `init_pg` is only
  reachable through the decorator).

### 6.6 Skips, GPU counts, and collection-time stamps

- `skip_if_lt_x_gpu(n)` stamps `_min_gpus_required` on the function
  (`common_distributed.py:238`) and stamps survive `functools.wraps` through
  `instantiate_test`; `test/conftest.py:519-542` reads both `_min_gpus_required` and
  `_required_world_size` at collection to place the test in a multigpu shard. The stamp never
  skips anything at runtime.
- With a continuous base the only early-enough skip is inside `_get_world_size` or `_init_pg`
  (`unittest.SkipTest` / `sys.exit(TEST_SKIPS[...].exit_code)`); a decorator skip runs after the
  workers exist.
- Stamping `_min_gpus_required` by hand remains legitimate when the CI shard need (4 devices)
  differs from the rank count (2): the two are different questions, and the stamp is the only
  way to express the shard need.

## 7. Census at `5cda694259e` (`test/` + `torch/testing/`, `*.py`)

| base | files | direct subclasses | typical use |
|---|---:|---:|---|
| `MultiProcessTestCase` | 38 | 59 | backend conformance, PG lifecycle |
| `DistributedTestBase` | 8 | 9 | test-built PG with custom backend/world_size |
| `MultiThreadedTestCase` | 14 | 12 | in-proc collectives, DTensor op checks |
| `MultiProcContinuousTest` | 41 | 60 | multi-GPU suites that tolerate reuse |
| `DTensorTestBase` | 33 | 52 | `@with_comms` per method |
| `DTensorContinuousTestBase` | 42 | 63 | migrated DTensor suites |
| `FSDPTest` | 18 | 28 | FSDP1 legacy, isolation-required suites |
| `FSDPTestMultiThread` | 15 | 41 | FSDP API validation |
| `FSDPTestContinuous` | 47 | 61 | FSDP2 collectives |
| `ShardedTensorTestBase` | 13 | 22 | `ShardedTensor` (own `with_comms`, nccl) |

By area: `test/distributed/tensor/` 38 continuous vs 26 `DTensorTestBase`;
`test/distributed/checkpoint/` 16 vs 15 (+5 raw `MultiProcContinuousTest`);
`test/distributed/fsdp/` 39 vs 11. Device-mesh tests still live on `DTensorTestBase`
(`test/distributed/test_device_mesh.py:69`). There is **no** `DeviceMeshTestBase` anywhere in the
tree — a review comment citing it is wrong.

## 8. Regenerating the anchors

```bash
cd /path/to/pytorch
git log -1 --format=%h
grep -n "^class .*Test" torch/testing/_internal/common_distributed.py \
  torch/testing/_internal/distributed/_tensor/common_dtensor.py \
  torch/testing/_internal/common_fsdp.py
for C in MultiProcessTestCase DistributedTestBase MultiThreadedTestCase \
         MultiProcContinuousTest DTensorTestBase DTensorContinuousTestBase \
         FSDPTest FSDPTestMultiThread FSDPTestContinuous; do
  printf '%-28s %s\n' "$C" "$(grep -rlE "\b$C\b" test torch/testing --include=*.py | wc -l)"
done
```
