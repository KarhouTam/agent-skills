# Changelog

## 2026-12-15 — allowlist 只豁免旧账：新增行上的 TEST_LINTER 报错不再被吞掉

一次批量 review 里，两个 PR（#191093、#193413）新拆出的测试类都缺 `hw_classification`，
reviewer 却都没报：它们的文件在官方 allowlist 上，II.12 那句「不要重新上报 allowlist
豁免文件里的违规」被读成了「这个文件什么都不用管」，于是「文件已有的旧违规」和「本 PR
新写下的违规」混为一谈。空 allowlist 复检本来就在跑，只是它的报错被丢掉了——只用它判
「条目是否过期」。

修法是让复检的报错也有去处：新增行上的 error 一律产出
`check: "TEST_LINTER_NEW_CODE"` 的 pre-pass finding（Blocker，与 `TEST_LINTER`、
`TEST_LINTER_ALLOWLIST` 同级，单独即可判 `changes_requested`）。判定完全确定性，
不依赖 reviewer 对 allowlist 语义的理解；II.12 的措辞也一并收紧为「豁免只覆盖本 PR 之前
就存在的行」。实测命中：191093 的 `TestPartitionedScatterOptGeneric`（head:1333）、
193413 的 `TestSelectAlgorithm`/`TestSelectAlgorithmOnlyXPU`/
`TestTemplateRenderOnlyCPU`（head:408/1077/2381），且未对未改动行误报。

| 文件 | 变更 |
| --- | --- |
| `scripts/test_linter_gate.py` | 空 allowlist 复检同时产出 stale-entry 与新增行报错（`TEST_LINTER_NEW_CODE`） |
| `agent/skills/review-test-refactoring/SKILL.md` | II.11 增加该 check 的 Blocker 归属；II.12 收紧 allowlist 豁免范围 |
| `agent/prompts/reviewer.md` / `reviewer_batch.md` | pre-pass 清单补第四条，Blocker 判定补新 check |
| `SKILL.md` / `README.md` | 同步 gate 描述 |
| `tests/test_review_queue.py` | 新增「新增行报错被报出」与「未改动行的旧违规仍豁免」两例 |


## 2026-12-04 — 实例化机制随类走：非 ACCELERATOR 类不再被要求加 `device`

review 与 refactor 两侧此前都默认「device-specific 类必须 `instantiate_device_type_tests(only_for=...)`」，
于是评审会要求作者给一个本来就硬编码设备的类补 `device` 形参，纯属噪声：注入的值永远只有那一个设备。
新规则以类自身已有机制为准：已经在 `instantiate_device_type_tests` 上的类保留该调用，每个方法照旧带
`device`（机制本就要注入）；本来就是普通 `TestCase` 的类保持原样，不加 `device`、也不新增实例化。
`ACCELERATOR` 是唯一「机制即定义」的标签。GENERIC/CPU 违反属 Blocker（TEST_LINTER 本就会拒），
CUDA/MPS/XPU 新增则记 Major。基线里已有的实例化调用不再算问题，分布式连续基类
（`MultiProcContinuousTest` 等）注入的 `device` 亦然。

| 文件 | 变更 |
| --- | --- |
| `agent/skills/review-test-refactoring/SKILL.md` | §3 新增「实例化随类走」规则与严重度表；§6/§7/§9 同步口径 |
| `agent/skills/refactor-test-decoupling/SKILL.md` | device-specific 策略改为「保留原机制，只加标签」，并补一条 Plain TestCase 机制 |
| `agent/prompts/coder.md` / `agent/prompts/checker.md` | 同步：不新增 `device`/实例化，已实例化的类保留 `device` |
| `SKILL.md` / `README.md` | 同步 device-specific 的机制描述 |

## 2026-12-03 — 新增分布式测试骨架目录 `reference/distributed/test_harness_catalog.md`

测试分类 PR 经常顺手换掉分布式测试的基类（如 `DTensorTestBase` →
`MultiProcContinuousTest`），而这种改动在测试体的 diff 里看不出来：换成连续 worker 后，
进程与进程组的生命周期、rank 数量、skip 的触发时机、失败是否连带跳过同类的其余用例都会变。
此前 reviewer 只能凭记忆判断，这次把实测结论沉淀成目录：每个基类的 spawn 模型、PG 归属、
`world_size` 来源、`backend_str`/`_init_pg`/`_cleanup_worker` 钩子、设备绑定方式，以及
判断「基类切换是否合理」的规则。关键结论：fresh → continuous 是仓库既定方向（反向需指出具体
的隔离理由）；`MultiProcContinuousTest` 上手写 `backend_str` + `_init_pg` 重复了
`DTensorContinuousTestBase`；`@with_comms` 在连续基类上是空转、在 `DTensorTestBase` 上是
PG 的唯一来源；注入的 `device` 在每个 rank 都是 0 号卡，只有 `.type` 可用；写在通用类里的
`device_type`/`_resolved_device_type` 覆盖会被 device 基类遮蔽而永不执行。

| 文件 | 变更 |
| --- | --- |
| `reference/distributed/test_harness_catalog.md` | 新增：基类清单、决策表、基类切换的审查规则、陷阱与用量普查 |
| `agent/skills/review-test-refactoring/SKILL.md` | 新增 distributed 参考小节，指向该目录 |
| `agent/prompts/reviewer.md` | review 步骤新增第 5 步：分布式文件先读目录，再核对源码 |

## 2026-12-01 — 新增独立脚本 `pr_trigger_ci.py`（批量触发 CI）

不依赖既有状态机与 harness，按行读取 `agent_space/pr_needs_trigger_ci.txt`（每行
一个 GitHub PR URL，空行与 `#` 注释忽略），一次扫描为每个 PR 批准其 head commit
上处于 `action_required` 的工作流运行（`POST /actions/runs/{id}/approve`）——这
正是 GitHub 挂起、需人工放行的那一批运行，批准后 CI 才真正开跑。draft PR 与普通
PR 同样处理（草稿的 CI 同样被挂起），只有 closed/merged 的 PR 被丢弃。PR 之间以
4 worker 并发处理，单个 PR 只需两三次网络往返。

一次扫描只删掉它已经了结的行（已触发/已在跑/已丢弃），失败的行留在文件里，因此
一次连接抖动只换来一次重试而不是丢掉这个 PR——重跑同一条命令就接着处理；当所有
PR 都了结时整个队列清空，注释与空行不留下。瞬时网络错误（连接重置/超时/5xx）本身
也按 2/4/8 秒退避重试共 4 次。`--dry-run` 只打印决策，不批准也不改文件。任一 `gh`
调用最终失败时退出码为 1。

| 文件 | 变更 |
| --- | --- |
| `pr_trigger_ci.py` | 新增批处理脚本（仅 stdlib + `gh` CLI） |
| `tests/test_pr_trigger_ci.py` | 新增用例：draft 也触发、closed 丢弃、dry-run 零副作用、已批准计为成功、失败行留存待重跑 |

## 2026-11-28 — reviewer 先核对 PR 描述的前提是否仍成立

review queue 里的 PR 可能躺了几个月。描述里的动机（"`TestFoo` 里写死了 CUDA，
所以我把 helper 抽出来"）在写的时候成立，但 `main` 可能早已把那段写死的代码
改成 device-agnostic——此时整个 PR 是多余的，逐行挑毛病毫无意义。review skill
因此新增 **II.2a**：reviewer 先读 `body`（`gh pr view --json title,body,createdAt`），
把其中关于"当前代码仍然写死 / 只跑 CPU / 重复 / 缺失"的可核查论断逐条拿到
`main` 上验证（`gh api "repos/pytorch/pytorch/contents/<path>?ref=main"` 或
`git show origin/main:<path>`；PR diff 的 merge base 不能当现状证据）。论断已不
成立时产出一条 Major、`code-quality` finding，锚在该 PR 仍改动的代码上；整个
PR 都建立在这个前提上时，`summary` 直接说明它更像"该关掉"而不是"该修"（rebase
也救不了）。前提只部分过时的按条报，不按文件重复；空描述或模板式描述不臆造前提。
该 finding 照 II.11 计入 verdict，所以前提过时本身就会让 PR 变成
`changes_requested`。

| 文件 | 变更 |
| --- | --- |
| `agent/skills/review-test-refactoring/SKILL.md` | 新增 II.2a 前提核对（Major，计入 II.11） |
| `agent/prompts/reviewer.md` | Step 1 取 `body`；新增 Step 2 前提核对，其余步骤顺延 |
| `agent/prompts/reviewer_batch.md` | 同上（Codex 内联批量模式） |
| `SKILL.md`、`README.md` | review queue 的 Review 步骤说明补 II.2a |

## 2026-11-23 — review queue 新增 stale allowlist 检查（Blocker）

refactor 把一个被 `test_linter_allowlist.json` 豁免的 test 文件修好后，必须同时删掉
对应条目，否则该条目会永久把这个文件从后续 lint 中隐藏。review queue 的
TEST_LINTER gate 因此多跑一遍：对被官方 allowlist 豁免的改动 test 文件，用空
allowlist 重新 lint（`scripts/test_linter_gate.py::_stale_allowlist_entries`）；
文件已能独立通过、而 PR head 的 `tools/linter/adapters/test_linter_allowlist.json`
仍列着它时，产出 `check: "TEST_LINTER_ALLOWLIST"` 的 pre-pass finding。按 II.11
该 finding 是 Blocker，reviewer 不再自行推导。gate 因 PR 改动 allowlist 而
`skipped` 时该检查照常运行（读 PR head 的 allowlist，而非 diff）；PR 删掉条目即视为
已修好，仍在报错的文件保留条目、不产生 finding。

| 文件 | 变更 |
| --- | --- |
| `scripts/test_linter_gate.py` | gate 增加空 allowlist 复检与 `TEST_LINTER_ALLOWLIST` finding |
| `agent/skills/review-test-refactoring/SKILL.md` | II.12 记录第六个机械化来源；II.11 明确其为 Blocker |
| `agent/prompts/reviewer.md`、`agent/prompts/reviewer_batch.md` | pre-pass 说明与 Blocker 映射 |
| `SKILL.md`、`README.md` | review queue 流程补 stale allowlist 检查 |
| `tests/test_review_queue.py` | 用例：过期条目被标记、条目已删不报、仍需条目不报 |

## 2026-11-13 — 新增独立脚本 `pr_monitor.py`（PR 标签批处理）

不依赖既有状态机与 harness，按行读取 `agent_space/pr_needs_monitor.txt`（每行一个
GitHub PR URL，空行与 `#` 注释忽略），一次扫描完成：给既无 `in progress` 也无
`ready for review` 的 PR 打上 `in progress`；把已 `ready for review` 且已无
`in progress` 的 PR 追加到 `agent_space/pr_ready_for_review.txt` 并从监控文件移除；
关闭/合并的 PR 直接从监控文件丢弃。以 GitHub 标签为唯一状态源，因此无本地状态、
可重复执行：不会重复打标签，不会重复追加 ready 条目，也不会把外部评审已移除的
`in progress` 加回去；两个标签同时存在的 PR 只报告、不动。`--dry-run` 只打印决策，
不改 GitHub 也不改文件；任一 `gh` 调用失败时退出码为 1。

| 文件 | 变更 |
| --- | --- |
| `pr_monitor.py` | 新增批处理脚本（仅 stdlib + `gh` CLI） |
| `tests/test_pr_monitor.py` | 新增用例：打标签/移动/等待/丢弃、dry-run 零副作用、ready 去重、失败保留 |

## 2026-11-10 — 新增 dsh（DeepSeek Harness）harness

按既有 harness 插件层（一模块 + 一行注册表）接入 dsh：`--harness dsh` 与
`PYTORCH_TEST_REFACTOR_HARNESS=dsh` 均可用，其余 harness 行为不变。

- **委派**：`spawn` 发射 `subagent`（`description` + `prompt`，后台运行、立即
  返回 agent id）；`followup` 发射 `send_message`——同一个 id 同时写在
  `agent_id` 与 `target` 下（原版 dsh 取 `agent_id`，启用 Agent Teams 时取
  `target`；若 id 被拒——plain subagent 不是 Team 成员——按 note 回落
  fallback）；fallback 复用 `build_respawn_task` 重建完整角色 prompt 后重新
  spawn。`supports_delegated_agents = True`，因此 ingest / apply-ingest /
  review-queue 与 Claude 一样走子 agent 分支（每个 PR 一个 reviewer）。
- **等待语义**：dsh 的 `subagent` 没有阻塞等待，完成通知会开启执行者的下一
  轮；各类 note 因此明确「派发后可结束本轮、不要轮询」。
- **CI 等待**：`CronCreate` 改为 `schedule_create`（`target: this_session`，
  rrule 为 `DTSTART:<UTC now+7min>\nRRULE:FREQ=MINUTELY;INTERVAL=7`），
  CI 绿灯后用 `schedule_list` + `schedule_edit(action=delete)` 清理。
- **权限**：dsh 没有 Claude 的 `permissions.deny` 清单，`git_preflight` 恒空，
  debugger 能否 commit/push 由会话的 sandbox/approval 策略决定。
- **测试**：`tests/test_harness.py` 增加 dsh 的 spawn / followup / CI 等待契约
  与注册表断言（全套 115 passed）。
- 附带修复：`_emit_done` 的 finalize `next_steps` 改用 `_cmd()` 生成，把
  `--harness` 一并写进 CI 启动命令（此前硬编码为缺省 harness）。

| 文件 | 变更 |
| --- | --- |
| `agent/harnesses/dsh.py` | 新增 `DshHarness` |
| `agent/harnesses/__init__.py` | 注册 `dsh` |
| `orchestrator.py` | `_emit_done` 写入 harness 选择 |
| `tests/test_harness.py` | dsh 契约测试 |
| `SKILL.md`、`CLAUDE.md`、`README.md`、`agent/skills/ci-automation/SKILL.md` | 文档按 dsh 补充 |

## 2026-10-31 — MPS 改为保守立场：review 不再要求 `allow_mps=True`

用户决定：不主动纳入 MPS，也不在 review 里建议别人加。此前 II.4f 的第一行
把「标了 `ACCELERATOR` 却没传 `allow_mps=True`」判成 Minor「声称与实例化
不一致」，并写出 `allow_mps=True, allow_xpu=True` 是最新重构形态——这一条
直接制造了误导性评论：10-31 这批 9 个 PR 里有 4 个（192961/193088/193281/
193359）收到「请加 allow_mps=True」的 Minor，而作者根本没有义务验证 MPS。

- **II.4f 重写**：删除 incomplete-claim 行，改成两行。第一行明确「不实例化
  MPS 的 `ACCELERATOR` 类是规定的保守形态，不是 finding，reviewer 不得以任何
  形式（含 Minor）建议加 `allow_mps=True`」；第二行把方向反过来——PR 自己
  传了 `allow_mps=True`（或用 `@onlyAccelerator` 新建 MPS 变体）而类里跑不
  起来才是 Major，且建议的修法是关掉声明/收窄 `only_for`，不是补一堆 skip。
  段落里加「MPS is claimed, never advised」的总则，尾部归段说明随之改写。
- **Part I §1b** 的 MPS coverage safety 追加保守句；**§7** 的
  `allow_mps` args missing 行注明缺 `allow_mps=True` 不属于该 pitfall。
- **II.10 归段表**：II.4f 的引用由「incomplete-claim 行」改为「MPS-claim 行
  归 Testing」，Test Patterns 不再引用 II.4f。
- 本批 `pr_<n>_result.json` 按新规则修订并重新渲染
  `agent_space/pr_reviews/pending_publication.md`：4 个 MPS Minor 删除
  （193088 另有 Blocker、193281/193359 另有 Major，verdict 不变），
  190521 的 Major 保留但修法收敛为「去掉 `allow_mps=True`」，不再给
  「给 MPS 补 skip 以兑现声明」的选项。

## 2026-10-29 — review 直发 PR：TEST_LINTER 强制 gate + 用户把关的两段式发布

PR review queue 的发表方式整体改造。此前每批 review 以一条 comment 发布到
`cosdt/pytorch-initial-pr-reviews#1`；现在 review 直接落到每个 PR 本身，且
发表前多一道人工把关。三个事实驱动这次改动：官方 `TEST_LINTER` 已于
2026-10-14 落地（pytorch/pytorch#190173）并在 2026-10-28 成为 blocking CI
check（#201837）；review-queue 的 comment 应发在 PR 上而非固定的 SYNC
issue；发表内容必须英文、简洁，并由用户先行审定。

### 强制 TEST_LINTER gate（`scripts/test_linter_gate.py` 新增）

- vendored 官方 linter：`scripts/linter.py` 全文替换为上游
  `tools/linter/adapters/test_linter.py`（钉在
  `7f99c7182fd81e38432873f686c205e459b7814d`，即 blocking 提交），并新增
  vendored `scripts/test_linter_allowlist.json`（同 SHA，857 条）。上游
  `check_file`/`LintSeverity` 接口保持兼容，`flow.py` 与 `verify.py`
  的 Phase 5 lint 硬 gate 改用官方实现后直接获得 accelerator-API 检查、
  嵌套语句扫描与 allowlist 机制。本地路径布局下 allowlist 相对路径不会
  命中，本地保持与旧实现相同的全严格行为（有意为之）。
- gate 以镜像布局运行：把 vendored 脚本+allowlist 复制到
  `agent_space/pr_reviews/linter_gate/pr_<n>/tools/linter/adapters/`，PR
  head 版本的改动 test 文件写入原相对路径，`cwd=<root>` 下运行——allowlist
  的相对路径匹配与官方 CI 一致。改动文件上限 30；PR head 拉取失败、子进程
  失败一律 `ran:false`，PR 留 pending（gate 强制 = 未经 gate 不 review）。
- pre-pass `pr_<n>_prepass.json` 新增 `lint_gate` 键；PR 同时改
  `test_linter_allowlist.json` 时记
  `skipped:true reason:allowlist_changed`，由 reviewer 按 II.12 的 allowlist
  段自行裁决（非 lint 规则变更的新增 = Major）。
- `review-test-refactoring/SKILL.md`：II.12 增第 5 个机械化来源
  （TEST_LINTER gate），II.11 明确其 error 即 Blocker、单独足以
  `changes_requested`；II.1 第 4 条为 lint 报告开例外。reviewer prompt 明示
  gate 权威与 skip 语义，`ran:false` 时直接以 `success:false` 收场。

### review 发表：直发 PR、英文、用户把关

- 事件规则：机器一律以 `COMMENT` 事件发表（**不再发布 REQUEST_CHANGES**；
  永不 APPROVE；作者本人照旧降级 COMMENT）。II.11 的语义 verdict
  （Blocker/Major ⇒ `changes_requested`）记在发布节 `verdict:` 头与归档里，
  仍驱动"作者推新 commit 就重新 review"的 re-admit；`event:` 行仅当用户
  亲手改为 `REQUEST_CHANGES` 时才会请求 changes。
- body 与 inline 全部英文（原中文输出与 `通过/需修改` 标签全部移除）；body
  末尾固定附加签名 `_Generated by my agent. Reviewed by the user._`；
  inline 为 finding 新增 `inline` 字段的一句话文本（未写时回退 description）。
- reviewer 输出里 inline 只对锚定 finding 生成：锚点 = `file:line` 落在该
  PR diff 新增行上（walker 提炼为 `verify.added_line_map`，与 pre-pass 共
  用同一实现防漂移）；未锚定 finding 只进 body 列表。
- 两段式发布：review 完成后 deterministic draft 把全部待发内容渲染到
  `agent_space/pr_reviews/pending_publication.md`（每 PR 一节：`event:`/
  `head:`/body fence（逐字发表、含 note）+ 若干 ```comment``` fence），
  orchestrator 输出 `needs_publish` 并停止，**不经用户批准不碰 GitHub**。
  用户可改任意文本/事件、删 inline 块或整节（删节 = 跳过该 PR）、甚至新增
  inline 块。用户明确指示后 `--review-queue --publish` 重新读取文档逐节提交
  （REST create-review：`commit_id`+`event`+`body`+`comments{path,line,side}`）；
  发布成功的 PR 归档 `review_url`、移出 pending list、其节从文档删除；失败
  的节原样保留可重跑（残留风险：中途崩溃会重发一节，已在文档头注明）。
- 英文校验：draft 检测 CJK 字符并在该节加 `lang-note:` 提示用户先行翻译；
  防护栏保证 fence 内容无 ``` 行。新批 guard：`pending_publication.md` 存在
  时拒绝开启新批（先 `--publish` 或删除文件）。
- `ReviewOps._publish` → `_draft`；`ReviewOpsState` 删 `comment_url`/
  `comment_path`、增 `ledger_path`；orchestrator 新增 `--publish [FILE]`
  与 `needs_publish`/done 双 emit；`utils.py` 删 `PR_REVIEW_ISSUE_*`。
  merged/closed 与无 test 改动 PR 改在 draft 时静默归档，不再有任何 comment。

| 文件 | 变化 |
|---|---|
| `scripts/linter.py` + `scripts/test_linter_allowlist.json` | vendored 官方 linter（钉 SHA）与 allowlist |
| `scripts/test_linter_gate.py` | 新增：强制 lint gate runner（镜像布局 + head 文件拉取 + JSONL 解析） |
| `scripts/review_queue.py` | pre-pass 接入 gate；新增 pending-publication ledger 的 draft/parse/publish；删除 issue comment 逻辑 |
| `scripts/verify.py` | 提炼 `_walk_added_lines`/`added_line_map`（pre-pass 与锚点共用） |
| `review_ops.py` | select→review→draft 状态机；pre-pass/gate 失败入 failed 桶；新批 guard |
| `orchestrator.py` | `--publish [FILE]`；`needs_publish` emit；done 分支重写 |
| `state.py` | `PrReviewFinding.inline`；`PrReviewResult.review_url`；`ReviewOpsState.ledger_path` |
| `agent/prompts/reviewer*.md` | 英文输出；`inline` 字段；lint gate 权威与 skip 语义 |
| `agent/skills/review-test-refactoring/SKILL.md` | II.1/II.11/II.12 gate 与英文 verdict |
| `SKILL.md`、`README.md`、`CLAUDE.md` | 两段式发表流程与 gate 文档 |

### 测试

- `tests/test_linter.py` 对齐 vendored 语义：undecodable 文件按上游行为抛
  `UnicodeDecodeError`、`[parse_error]` 仅语法错误时报告、保持
  hw_classification 强制、GENERIC 类内 accelerator-API 报错、allowlist 命中
  静默跳过。
- `tests/test_review_queue.py` 重写发表相关测试：ledger render/parse 往返
  （含用户删改 inline 块/事件）、publish payload 断言（事件映射、自评降级、
  锚点分流、body 原文含 note）、head 移动跳过留 pending、失败节保留、归档
  记 `review_url`、新批 guard、lint gate 夹具端到端。

## 2026-10-12 — graph 字段知识入库：基础设施普查与双轴耦合模型

为 `graph` 字段补上第一份字段级参考知识。做法是先把「图模式测试基建长什么样」摸清并固化成
可复跑的普查，再据此决定**暂不改规则**（见 ADR-0001）：graph 字段仍走 field-agnostic 基线，
`compute_applicable_rules()` 仍只返回 `["cleanup"]`，本次不动规则集、状态机与 prompt 语义。

### 字段知识文档（`reference/graph/test_infra.md`）

七节：作用域 / 基类 / 生成机制 / sentinel 账本 / runner 集成 / 双轴耦合 / 重构含义与验证。
覆盖 fx、dynamo、inductor、aoti、export、onnx 六个家族（391 文件、523K LOC、468 条被 runner
执行）；jit、cpython、functorch、higher_order_ops、lazy、tensorexpr 与顶层图 IR 文件明列为
超出范围，避免日后误以为知识有缺口。文档每条断言带 `path:line`。

- **基类**是一条链：`common_utils.TestCase:3777` → `torch/_dynamo/test_case.py:129` →
  `torch/_inductor/test_case.py:17`，外加 `test/inductor/test_torchinductor.py:387` 的文件局部
  类（`test_xpu_basic.py:14-17` 反向 import 它）与自成体系的 ONNX。两个反直觉点已记录：
  `DynamoTestCase` 自己不做 dynamo reset（`torch/_dynamo/CLAUDE.md` 的说法已过时），
  `assertEqual` 在 `debug_disable_compile_counter` 下会变成空操作。
- **生成机制**五种，其中「带 patch 的类克隆」三套（`make_test_cls_with_patches`、
  `copy_tests`+`TestFailure`、`make_test_cls_with_mocked_export`）才是图模式测试矩阵的主体。
  两套机制并存且不可组合：`test_torchinductor_codegen_dynamic_shapes.py:711-745` 已把 GPU 变体
  迁到 `instantiate_device_type_tests`，因后者没有 per-suffix 失败钩子只能手工搬移
  `test_failures`——任何「统一生成机制」的重构不搬这份数据就会静默丢 skip。
- **双轴模型**：设备轴（Inductor 主导：`GPU_TYPE` 3568 行、`@requires_gpu` 403）与后端/模式轴
  （类克隆生成器）。目标语言用 `HardwareClassification`，`GENERIC` 恰好对应后端轴。另一个
  量化事实：`@onlyXPU` 在整个字段出现 0 次，XPU 仅以 `@skipXPUIf`（inductor 82 处）存在。
- **sentinel 账本**是真正的重构约束：9362 个空文件名即 key（`Class.method`），
  `dynamo_skips` 88%、`inductor_expected_failures` 98% 带设备后缀；改名或移动测试没有任何
  静态检查能发现孤儿条目，覆盖率静默消失。

### 可复跑普查（`scripts/graph_test_infra_census.py`）

一次读取清单内文件，产出家族分布、基类（AST 与 import 双口径，基类口径只保留 harness 基类）、
生成机制与耦合计数、最严重硬编码 CUDA 文件、账本规模与设备后缀占比、以及清单自身的缺陷检查。
stdout 打 markdown，`--write` 写 `reference/graph/test_infra_census.json`；两份产物钉在
HEAD `79f8150273e`。`routed=468` 与 102 格耦合计数经独立统计交叉验证一致。

### 清单修复（`reference/graph/test_list.txt`）

588 行 → 582 条：删除 HEAD 已不存在的 `test/fx/test_shape_inference.py`、非测试文件
`test/export/testing.py`、4 条重复的 inductor AOTI 条目，并补文件末尾换行（git diff 计
7 删 1 增，其中 1 增即末尾换行）。字段成员是 `resolve_field()` 的唯一真相，带缺陷的清单会直接
污染字段归属与后续统计。

### 提示词接线、术语与决策记录

- 三个 `agent/prompts/*_baseline.md` 增加条件指针：若 `{ref_dir}/test_infra.md` 存在则先读；
  `agent/tasks.py` 为 `coder_baseline` 补 `ref_dir`（此前只有 analyst/checker 拿到）。采用现成
  的 `{ref_dir}` 而非新增字段变量，`distributed` 字段日后放同名文件即自动生效。
- 新增 `docs/adr/0001-graph-field-knowledge-model.md`：记录「先以字段知识入场、暂不改规则」与
  「双轴耦合模型」两个决策及被否方案（直接写完整 profile / 永久留在基线 / 只分析现代编译栈）。
- 新增 skill 根 `GLOSSARY.md`：15 个跨字段共用术语（refactoring field、family、strategy、
  generic test class、device-type instantiation、generation mechanism、sentinel ledger、
  hardware classification 等），每个附 `_Avoid_` 别名。skill 目录此前无术语表，上游
  `GLOSSARY.md` 只讲 op/kernel/JIT，不适合承载工作流词汇。

### 测试

新增 `tests/test_graph_field_knowledge.py`（4 项）：清单清洁度、清单路径必须全部归类、
文档的耦合表/家族表/账本表与普查 JSON 逐格一致。该测试当场抓出 2 条无人认领的清单路径
（`test_compile_benchmark_util.py`、`test_triton_utils.py`），已归入「top-level compile
utilities」超范围行。全套 91 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `reference/graph/test_infra.md` | 新增：graph 字段基础设施参考（七节，全量 `path:line` 引用） |
| `reference/graph/test_infra_census.md`、`reference/graph/test_infra_census.json` | 新增：普查的人读与机读产物 |
| `scripts/graph_test_infra_census.py` | 新增：家族/基类/生成机制/耦合普查与清单缺陷检查 |
| `reference/graph/test_list.txt` | 588 → 582：删失效路径、非测试文件与重复项，补尾换行 |
| `agent/prompts/analyst_baseline.md`、`coder_baseline.md`、`checker_baseline.md` | 条件指针：`{ref_dir}/test_infra.md` 存在则先读 |
| `agent/tasks.py` | `coder_baseline` 传入 `{ref_dir}` |
| `GLOSSARY.md` | 新增：跨字段测试基建术语表 |
| `docs/adr/0001-graph-field-knowledge-model.md` | 新增：知识先行 + 双轴耦合模型决策 |
| `tests/test_graph_field_knowledge.py` | 新增：清单分类与文档-普查一致性回归 |

### 数据来源

- PyTorch `79f8150273e`（`scripts/graph_test_infra_census.py` 的扫描对象）
- 关键上游符号位置：`torch/testing/_internal/common_utils.py`（`TestCase`、
  `HardwareClassification`、sentinel 判定点）、`torch/_dynamo/test_case.py`、
  `torch/_inductor/test_case.py`、`torch/testing/_internal/common_device_type.py`、
  `torch/testing/_internal/dynamo_test_failures.py`、`tools/testing/discover_tests.py`

## 2026-10-08 — 缺陷修复：跨进程续跑、分页丢失与评审门禁

对状态机、侧车与确定性脚本做了一轮通读，修复以下缺陷（均有回归测试覆盖）。

### 跨进程续跑（`flow.py`、`state.py`）

- `flow_state.json` 补齐 `signal` / `lint_gate_pending` / `lint_retry_count`。此前恢复时
  `signal` 恒为 `done`，`_run_phases` 的 `(phase=="fix", RELAY_FINDINGS)` 守卫不生效：
  新进程会重新拉起已完成的 Phase 6 评审，使 `--feed coder` 落在 `review` 阶段报错，
  评审修复轮次实际无法跨进程完成；lint 门禁的重试计数也被重置，3 次上限形同虚设。
- `review_findings.json` 现在会写入（`feed_review_findings` / `_enter_lint_fix`），
  `_phase_review()` 清空时删除。此前该文件只读不写，恢复时会重复触发强制的最终评审。
- 修复轮 verification 通过后，把上一轮 findings 标记为已解决（`all_clear=True`），
  `final_summary.md` 不再把已修复的问题列为未决。
- Phase 1 审计日志的 `git_dirty` 此前取自 `class_layout[0].test_count > 0`（无意义）；
  现在 `assess.py` 的结果写入 `RefactorState.git_dirty` 并如实记录。

### 侧车与确定性 CI（`orchestrator.py`、`ingest_ops.py`、`review_ops.py`、`scripts/*`）

- `ingest._gh_json` / `ci.get_bot_comment` 补 `--paginate --slurp` 并展平分页。
  GitHub 评论接口按最旧优先返回，此前只读第一页（30 条），最新评论与机器人提示不可见。
- `finalize_harvest` 游标改为「本批最新评论的 `created_at`」而非 finalize 时刻，
  `filter_new` 改为严格小于；修复 triage/draft 运行期间到达的评论被永久跳过的问题。
- `write_findings_md` 按 PR 分组落文件；此前多 PR 批次全部合并进第一个 PR 的文件。
- `ci.parse_bot_comment` 的 "broken on trunk" 正则要求动词必填：不再把 `is` 当作检查名，
  也消除触发的 `None.strip()` 崩溃（该异常会一路炸掉 CI cron）。
- `ci.classify_ci_state` 将非 `success/neutral/skipped` 的 completed 结论一律判失败；
  此前 `startup_failure`/`action_required`/`stale`/`""` 被当作全绿。
- `review_queue.select_pending` 保留 `head_oid`（此前丢失导致结论为 `需修改` 的 PR
  每天被重复评审）；`readmitted_urls` 传归档文件而非目录；`verdict_of` 对自相矛盾的
  `all_clear=True + Blocker` 判 `需修改`；全员评审失败时不再发布空评论。
- `IngestOps.feed_triage_result` 支持 prompt 允许的 `comment_id: list[int]`，
  此前抛 `TypeError: unhashable type: 'list'`。

### 确定性检查（`scripts/verify.py`、`scripts/linter.py`、`scripts/local_test.py`、`utils.py`）

- `_check_external_refs`：已按后缀重命名的新文件不再被判为 stale（此前该检查无解）。
- `_review_mechanics`：未跟踪文件的空 diff 现在回退整文件扫描，不再空过。
- `_check_skipifmps_coverage`：`@onlyCUDA`/`@onlyOn` → `@onlyAccelerator` 的放开
  同样要求 `@skipIfMPS`（此前只处理 `@onlyCPU`）。
- `_check_stale_patterns` / `_check_imports`：`device_type=` 只匹配模块级赋值且排除 `==`；
  导入审计按整词并忽略注释（`# … TEST_CUDA`、`test_onlyOnce` 不再误报）。
- `_find_class_end` 按缩进在类后的模块级语句处结束；`_check_class_split` 按整名匹配
  测试方法（`test_x` 不再命中 `test_x_extended`）。
- `local_test.run_local_tests` 把 JUnit 报告路径 `resolve()` 为绝对路径：子进程以
  `repo_root` 为 cwd，此前写入与读取目录不一致，导致结果恒为空、整轮被判
  environmental 并跳过 coder 修复循环。
- `local_test._classify_whole_run` 接收 stderr 并识别信号退出码（SIGSEGV→segfault，
  SIGKILL→oom）；`_parse_junit` 把 `unittest.expectedFailure` 通过（"Unexpected success"）
  记为 unexpected-success 而非失败。
- `linter.check_file` 捕获 `UnicodeDecodeError`（返回 parse_error 而非崩溃）；
  `hw_classification` 可经同文件基类继承（与上游 `getattr` 语义一致）。
- `utils.compute_line_ranges`：文件行数少于 coder 数时钳制 coder 数，不再产生
  `(start > end)` 的零宽区间。

### 简化与去重（源码净减约 300 行）

- **`scripts/ci.py` 删除死代码**：`create_branch`/`commit_changes`/`detect_fork_remote`/
  `push_branch`/`create_draft_pr`/`mark_pr_ready`/`leave_pr_comment` 无人调用——PR 的
  创建与推送本就由用户手动完成（模块 docstring 早已如此声明），代码与文档相反；
  一并删除用错端点且无人调用的 `get_check_run_log`，以及仅服务于上述函数的 `_run_git`。
- **`_run_gh` 三处重复合并**为 `utils.run_gh`（`ci.py`/`ingest.py`/`review_queue.py`
  改为 `from utils import run_gh as _run_gh`；测试仍可 monkeypatch 各模块的同名属性）。
  `scripts/ingest.py` 自带的 `CLAUDE_BOT_LOGIN` 副本改为直接 import `utils` 的常量。
- **`utils.py` 删除未被引用的常量**：`SUPPORTED_FIELDS`、`ANALYST_REPORT_MD`、`AUDIT_LOG`、
  `STATUS_FILE`、`RULE_ORDER`、`INGEST_STATE_FILE`、`HW_CLASSIFICATION_IMPORT`、
  `HW_CLASSIFICATION_MAP`、`STRATEGY_TO_HW_CLASSIFICATION`；`linter.REPO_ROOT`、
  `review_ops.BATCH_RESULT_FILE` 同理。
- **`state.py` 删除死字段/死模型**：`ClassInfo.base_class`、`CICheckRun.log_snippet`
  （从未赋值）、`CIFailure.debugger_verdict`/`debugger_rationale`/`fix_applied`、
  未被引用的 `CIDebuggerResult`、`FeedbackComment.pr_title`。
- **`scripts/verify.py`**：抽出 `_class_names()` 取代三处重复的类名解析；删除四个检查
  函数中从未使用的 `workspace`/`assessment` 参数与随之无用的 `_load_assessment`。
- **`scripts/linter.py`**：`_check_must_be_instantiated`/`_check_has_device_param` 各有
  一份同名重复定义（ACCELERATOR 与设备特定各注册一次），合并为一次注册两个分组。
- **`flow.py`**：`_estimate_diff_size` 的 `num_rules` 参数在公式中约掉（结果与规则数
  无关），删除该参数与误导性的"按规则分摊"docstring。
- **`agent/harnesses/codex.py`**：`spawn` 包装器与 `_spawn_spec` 合并为一个方法。

### 测试

新增 `tests/test_ci.py`、`tests/test_linter.py`、`tests/test_verify.py`，并在既有
测试中补充回归用例；全套 87 个测试通过。

## 2026-09-30 — 评审标准统一：侧车评审对齐 pr-review 通用标准

将 `--review-queue` 与 `--ingest-feedback` 两侧车的评审标准，从「仅解耦检查清单」
统一为 `agent/skills/review-test-refactoring/SKILL.md` 的 **Part I**（解耦标准）+
**Part II**（通用测试范围标准，改编自 `/root/pytorch/.claude/skills/pr-review`）；
此前两处标准完全无交集。

- **Part II 新增**（II.1–II.13）：评审哲学 9 条（按测试文件 diff 重述）、5 步流程
  （新增「先归并再起草」与「落笔前核对」）、范围外清单（kernel/codegen/autograd/
  nn internals/FX/dtype 提升表/张量子类/C++ 线程安全/CI job 位置）、测试模式与质量
  （存在性、框架一致性、错误条件、xfail 与 skip、共享逻辑）、通用代码质量、向后兼容、
  安全、线程安全、性能、归并优先阶梯（一段一 finding）、严重度与结论映射、
  机器可判检查、输出格式。
- **结论映射**：任一 Blocker/Major → `changes_requested`（需修改），否则
  `ready_for_human_review`（通过）；结论按 PR 计算，不按 finding、不按批。
- **机器可判子集唯一来源**：II.12 的四条（裸 `print`、裸 `assertRaises`、
  `weights_only=False`、残留 `@onlyCUDA`）在 `scripts/verify.py` 中定义一次——
  review-queue 以 `pre_pass_patch` 对 diff 新增行执行，Phase 5 的 `review_mechanics`
  改为对「本次改动行」执行（`git diff HEAD`，路径先折算为仓库相对，以同时支持相对
  与绝对路径），两者共用同一 pattern set，不再各自重复；diff 不可得时回退整文件并
  在 `details` 中写明范围。
- **独立盘点复核**（workflow `part-ii-inventory`：6 个 sweeper 覆盖 162 条清单 +
  完备性 critic）：修订 3 处，补入 3 条。修订——机器可判检查由「整体文件」收窄为
  「改动行」，不再把 PR 未触碰的既有 debug print 记在作者名下；II.4b 的 dtype 列表行
  仅在「与既有 helper 的集合相同」时判违规，刻意收窄的子集（双 dtype 设备对）不判；
  II.3 范围外补入 workflow/CI YAML（含其中 token）。补入——测试确定性（II.4c：期望值
  不得来自墙钟、无种子随机、无序 set/dict 迭代）、显式 `dtype=` 行、跨文件重复用例行
  （II.4e）、标签与所调 API 一致性（II.4b）。II.10 阶梯随之把 II.4c 的确定性/显式 dtype
  两行归入 Test Patterns。critic 其余 4 项经核对已符合（重命名的一致性检查见 II.6，
  helper 模块级状态见 II.8）。
- **xfail 与 skip 调和**：`coverage_preservation` 只把「设备命名的黑名单 skip」
  （`@skipIfMPS` 等）的消失判为覆盖率回退；通用条件 skip 转为 xfail 属标准要求，
  不再误报为回退。
- **review-queue**：新增 pre-pass（每 PR 写 `pr_<n>_prepass.json`，`gh pr diff` 失败
  记 `ran: false`）、结论行与严重度计数、finding 标注 `[Severity/Category]`、归档
  记录写入 `verdict` 与 `head_oid`；新增 **re-admit**（结论为 `需修改` 的归档 PR 在
  head commit 变化后回到队首，至多回查最近 30 条）。
- **ingest-feedback**：triage 按「会改哪条规则」归并到根因，多条评论合并为一条
  decision（`comment_id` 可为 list）；analyst 每条 `intent` 必须引用评论 id、指明目标
  规则（Part I 节或 Part II 子节）、说明不改的后果；机器可判规则改以 `verify.py`
  检查（`check_name` + `detection`）形式起草；无法同时指向规则与评论的草案丢弃而非猜测。
- **验收：13 个归档 PR 全量重放 + 逐 PR 对账 + 综合**（workflow `review-queue-acceptence`）。
  机制面 13/13 通过（II.10 八段枚举、II.11 严重度→结论映射无一例外）；
  191294 / 192200 / 192585 / 192890 / 192981 / 193525 的差异可由两条既定窄化（II.12 只算
  改动行、II.3 范围外）或新 Part II 规则解释。但标准整体未通过（综合判 `criteria_hold: false`，
  7 项无窄化可解释）：191419 / 192482 / 193326 / 193654 对**同一构造**——
  `instantiate_device_type_tests` 的加速器参数三元组——给出三种结论（误报 / 放行 / 漏报），
  说明结论由单遍判读而非标准决定；综合把「缺少决定论控制」列为本验收最弱点，并给出两步
  补救（对该构造补一条统一规则 + 对该构造重跑一遍）。
- **新增 II.4f「Accelator coverage accounting」**（对上述最弱点的第一步补救）：类的标签所声称
  的加速器集合 = 它实际实例化的集合（缺 `allow_mps` 的不完整声称 → Minor / Test Patterns；
  同目录兄弟也只用单个 flag 只能收窄影响面，不能把不完整声称变完整）；黑名单不得使集合为空
  （`except_for=("cpu",)` 本身是 Part I §9 的规定形式，不判；只有剩余加速器被平台门控、类可整体
  离场时才判 → Major / Testing）；扩大范围不是缺陷（§1b 的白名单放大，仅当放大的变体跑不动时判）。
  II.10 阶梯第 5/6 段随之引用；II.12 说明该项不做机器可判（需类标签与整段实参，非行内可判）。
- **复核纠错**：对账 pass 对 192482 断言「`inductor_utils.py:202` 已失效、实为 178」是错的——树中
  202 正是 `requires_triton = functools.partial(unittest.skipIf, not HAS_TRITON, "requires triton")`。
  另已核实两个安全分类器未审读的 agent（`replay:pr_192981`、`replay:pr_192482`）的 finding 锚点在
  树中成立（`def test_fsdp_training_state` 3975 与其上方 3974 的 `@unittest.skipIf(not HAS_GPU, …)`；
  `requires_triton` 定义与全仓 `@requires_triton()` 用法；`scripts/linter.py:115` 的 `_is_test_class`），
  且 replay 目录外无任何写入。
- **II.4f 验证**（workflow `review-queue-amendment-check`，重放 191419 / 192482 / 193326 / 193654,
  与归档基线对账）：加速器覆盖一族在四次重放中判法一致——一律 II.4f 的 incomplete-claim 行
  （Minor / Test Patterns）。上一轮 191419 无规则支撑的 finding 消失、192482 与 193326 的
  `allow_mps` 缺口由「丢失」转为「保留」、193654 从零 finding 转为报出该 Minor，摆动收敛。
  剩余未解释项不在该族内（192482 的 `_triton` 命名残留、193654 的 Major@50——注入了 `device`
  形参却从 `self.device_type` 取值、193654 的 Minor@115 的 `_cpu` 残留、一处
  `except_for="cpu"` 风格 nit 被误报），综合仍判 `criteria_hold: false`，并把「缺重跑/方差基线」
  列为最弱点。脚本自身缺陷（已修）：`replace_all` 只改到 Reconcile 的读路径（第 101 行），
  Replay 的写路径（第 80 行）未改，故 reconciler 被指向不存在的 `_result2.json`；四个 reconciler
  均自查后改读真实文件并在 `note` 里报告该不一致，故结论仍成立。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/skills/review-test-refactoring/SKILL.md` | 新增 Part II（II.1–II.13）与两段式引用；输出格式改为八段 finding + 结论；验收后补 II.4f（加速器覆盖记账）并接入 II.10 阶梯 |
| `agent/prompts/reviewer.md`、`agent/prompts/reviewer_batch.md` | 重写为两段式评审、pre-pass 读入、结论字段、八段 category 枚举 |
| `scripts/review_queue.py` | pre-pass 调用（复用 `pre_pass_patch`）、结论映射与渲染、`head_oid`、re-admit |
| `scripts/verify.py` | 新增 II.12 检查（唯一来源，`pre_pass_patch` 与 `review_mechanics` 共用同一 pattern set）；`review_mechanics` 按改动行（`git diff HEAD`）扫描，diff 不可得时回退整文件；新增 `_repo_relative` / `_commited_file_text` 共享 git 取路（绝对路径下不再静默空过）；`coverage_preservation` 与 xfail/skip 调和 |
| `state.py` | `PrReviewItem.head_oid`、`PrReviewResult.verdict` / `head_oid` |
| `review_ops.py` | select 阶段运行 pre-pass；回填 `head_oid`；`REVIEW_SKILL_PATH` 取自 `agent.tasks` |
| `agent/tasks.py` | 新增 `REVIEW_SKILL_PATH`；reviewer 任务传 pre-pass 文件与标准路径 |
| `agent/prompts/checker.md` | 两段式引用 + 机器可判检查小节 + 只报问题 |
| `agent/prompts/feedback_triage.md`、`agent/prompts/feedback_analyst.md` | 根因归并、规则绑定、机器可判检查起草 |
| `tests/test_review_queue.py` | 结论映射测试；pre-pass 只走新增行（含未触碰行带 print 的反例），60 项全通过 |

## 2026-08-26 — 策略术语替换：S1/S2/S3 → CPU-only / device-agnostic / device-specific

移除 S1/S2/S3 及 `Strategy1/2/3` 策略代号，统一为自解释术语：**CPU-only**（原 S1，
无设备依赖）、**device-agnostic**（原 S2，跨加速器通用）、**device-specific**（原 S3，
单加速器专属）。

- **代码标识符**：rule ID `strategy_1/2/3` → `cpu_only` / `device_agnostic` /
  `device_specific`；analyst 输出值 `"Strategy1/2/3"` → 同名 snake_case；
  `STRATEGY_TO_HW_CLASSIFICATION`、`compute_applicable_rules`、`verify.py` 的
  class_split 检查同步更新。
- **术语统一**：`accelerator-unrelated` → CPU-only、`accelerator-agnostic` /
  `device-generic` → device-agnostic、`accelerator-specific` → device-specific；
  prompts、SKILL.md、CLAUDE.md、参考文档、测试 fixture 与图表（overview /
  decision-tree 的 drawio + SVG）全部清扫。
- **兼容性**：当前无存量 `agent_space/refactor/` 工作区；如 resume 旧工作区，
  旧策略值不再被识别，需重新生成 analyst 报告。

## 2026-08-25 — Harness 插件层重构（任务构建与发射解耦）

将 harness 依赖从"`BaseAdapter` 大接口 + `CodexAdapter(ClaudeCodeAdapter)` 继承链"重构为
**共享任务构建 + 薄 Harness 协议**，使新增 harness 只写一个模块 + 一行注册表，核心零改动。

- **职责拆分**：原 `agent/adapter.py`（~20 方法）拆成三层——`agent/tasks.py`（harness 无关的
  `build_*` 任务构建器，全部 harness 复用）、`agent/harness.py`（精简 `AgentTask` + `Harness`
  协议）、`agent/harnesses/{claude,codex}.py`（发射 + 策略实现）。删除 `adapter.py`/
  `claude_code.py`/`codex.py`/`registry.py`。
- **`AgentTask` 精简**：移除 Claude 专属发射提示（`mode`/`run_in_background`/`agent_type`/
  `model`）与冗余的 `agent_id`（并入 `context["send_message_to"]`），只保留 `phase`/
  `agent_name`/`prompt`/`context`。per-role 权限模式移入 `ClaudeHarness` 的角色映射表。
- **发射收敛**：`task_to_spec`/`ci_task_to_spec`/`ingest_task_to_spec`/`review_task_to_spec`
  四个近重复发射器收敛为 `spawn()`/`followup()`；`build_ingest_inline_spec` 移入 orchestrator
  的 `_inline_instruction()`，由 `supports_delegated_agents` 能力标志门控。
- **核心去 harness 化**：`flow.py`/`ci_ops.py`/`ingest_ops.py`/`review_ops.py` 不再持有
  adapter，直接调用 `agent.tasks` 的 `build_*`；`review_ops` 的
  `harness_name == "codex"` 分支替换为 `supports_delegated_agents` 能力标志。
- **选择去硬编码**：`--harness` 的 `choices` 从 `HARNESSES` 注册表自动派生；`_cmd()` 恒写入
  `--harness <name>`（含默认 `claude`），移除 `!= "claude"` 特判。
- **测试**：`tests/test_harness.py` 重写为 Harness 协议契约（新增 `supports_delegated_agents`、
  `AgentTask` 精简、registry choices 自动派生）；其余 5 个测试文件迁移构造签名；全套 58 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/tasks.py` | 新增共享 `build_*` 任务构建器 + prompt/字段 helper（从 claude_code.py 迁入） |
| `agent/harness.py` | 新增精简 `AgentTask` + `Harness` 协议 |
| `agent/harnesses/{claude,codex}.py`、`__init__.py` | 新增 harness 发射/策略实现 + `HARNESSES` 注册表 |
| `agent/adapter.py`、`agent/claude_code.py`、`agent/codex.py`、`agent/registry.py` | 删除 |
| `flow.py`、`ci_ops.py`、`ingest_ops.py`、`review_ops.py` | 去 harness 化：移除 adapter 注入，改用 `agent.tasks` 构建器 |
| `orchestrator.py` | `get_harness`、能力标志、`spawn`/`followup`、`_inline_instruction`、`_cmd` 恒写 `--harness`、choices 自动派生 |
| `tests/*.py` | 迁移到新协议/构造签名；新增能力标志与 choices 派生测试 |
| `CLAUDE.md`、`README.md` | 更新架构与项目结构描述 |

## 2026-08-25 — Ingest sidecar 适配 Codex harness（inline 执行）

- **修复**：`--ingest-feedback` 与 `--apply-ingest` 在 Codex harness 下不再
  spawn triage/analyst/ruleset-editor 子代理。Codex MultiAgentV2 会把
  `spawn_agent` 的任务 message 记录为 assistant/commentary 信封而非
  user/task message（openai/codex#25458），导致子代理忽略任务并重跑
  orchestrator（表现为挂起、无结果、重复产出）。与 review queue 相同，
  Codex 改为 `method="inline"`：由 executor（main agent）自己执行
  triage/analyst/apply 步骤，把结果 JSON 写入 `feed_file` 后运行
  `on_complete.command`；Claude 保持 spawn 子代理不变。
- **实现**：`BaseAdapter.build_ingest_inline_spec()`（默认返回 None），
  `CodexAdapter` 覆写为 inline spec；`orchestrator._emit_ingest_action` 与
  `_run_apply_ingest` 优先使用 inline spec，无 harness 分支侵入 orchestrator。
  SKILL.md 的 ingest 章节与 daily cron prompt 更新为按 harness 分流。

## 2026-08-24 — Reviewer 反馈摄取（已应用）

- **Minor** [193124-3809809488](https://github.com/pytorch/pytorch/pull/193124#discussion_r3809809488) — 重构后遗留的孤儿 helper 函数未被覆盖：analyst/coder prompt 与 verify.py 只处理过期 import/符号，从不扫描无调用方的死 helper 函数。（目标：coder.md）
- **Major** [192741-3756398487](https://github.com/pytorch/pytorch/pull/192741#discussion_r3756398487) — S3 CUDA 类之外的残留 `@onlyCUDA` 装饰器能通过验证：`_check_stale_patterns` 从不标记 `@onlyCUDA`，`_check_imports` 只要文件任意位置出现 `@onlyCUDA` 装饰器即豁免 `onlyCUDA` import，导致遗留的 CUDA-only 装饰器从未被确定性捕获。（目标：verify.py、scripts/linter.py）
- **Major** [187926-5284009124](https://github.com/pytorch/pytorch/pull/187926#issuecomment-5284009124) — “半转换”缺口：测试新增了 device 参数但部分张量构造仍建在 CPU 上（`test_fliplr_invalid` 的 `torch.randn(42).to(dtype)` 忽略 device），且设备无关改动（`.cpu()` before `.numpy()`）被带入 `only_for="cpu"` 类成为死代码（`test_diagonal_multidim`）；coder.md 未记录或验证这些模式。（目标：coder.md）

## 2026-08-17 — PR Review Queue（每日批量 review sidecar，按 harness 分流）

新增独立 sidecar 模块 `review_ops.py`：读取 `agent_space/pr_needs_review.txt`
中的待 review PR，每天按批（`--limit N`，默认 10）做 diff-based review，并把
结果以一天一条 comment 发布到 `cosdt/pytorch-initial-pr-reviews#1`。

- **选择阶段（确定性）**：`scripts/review_queue.py` 通过 `gh pr view` 按 FIFO
  分类——open 且有 test 文件改动（`test/**`、`torch/testing/**`）的 PR 进入
  review 队列；merged/closed 或无 test 改动的 PR 记为“不适用”（在 comment
  中列出并归档）；元数据拉取失败的 PR 静默跳过、留在待处理列表。
- **Review 阶段（AI，按 harness 分流）**：Claude Code 每个 PR 一个 reviewer
  sub-agent、按 4 并发波次执行；Codex 由 executor（main agent）内联逐个 review
  （不 spawn 子 agent）。两者都复用 `review-test-refactoring` skill 的
  diff-based 模式，并写入 `agent_space/pr_reviews/pr_<n>_result.json`。
- **发布阶段（确定性）**：渲染一天一条 comment——每个 PR 一个 `<details>`
  折叠块（`@作者`、PR 状态、Blocker/Major/Minor 完整 findings），
  `gh issue comment` 发布到 tracking issue；归档已处理 PR 到
  `agent_space/pr_reviews/pr_reviewed.json`，并重写 `pr_needs_review.txt`
  （已处理移除、失败保留）。
- **失败语义**：review 失败或 PR 元数据拉取失败不出现在 comment 中、留在
  待处理列表下次重试；不适用项（merged/closed 或无 test 改动）在 comment
  中列出并归档。
- **为什么 Codex 分流**：Codex MultiAgentV2 会把 `spawn_agent` 的任务
  `message` 记录成 assistant/commentary 邮箱信封而非 user/task 消息
  （openai/codex#25458），spawn 出的 reviewer 会忽略自己的 review 任务并
  重跑 orchestrator，因此 Codex 改为 main agent 内联执行；Claude Code 的
  `Agent` 工具能正常下发任务，保留 sub-agent 模型。
- **编排入口**：`orchestrator.py` 新增 `--review-queue` / `--limit`，feed
  类型 `reviewer`；`ReviewOps` 状态持久化到
  `agent_space/pr_reviews/flow_state.json`。
- **测试**：新增 `tests/test_review_queue.py`（选择/渲染/发布/归档/内联与
  sub-agent 两条状态机路径/失败跳过），全套 54 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `review_ops.py` | 新增 ReviewOps 状态机（select → review → publish，按 harness 分流） |
| `scripts/review_queue.py` | 新增确定性逻辑：pending 加载/选择、gh 分类、comment 渲染、发布、归档、重写 pending |
| `agent/prompts/reviewer.md` | 新增单个 reviewer prompt（Claude 子 agent 模式） |
| `agent/prompts/reviewer_batch.md` | 新增内联批量 review 指令模板（Codex 模式） |
| `agent/adapter.py`、`agent/claude_code.py`、`agent/codex.py` | 新增 `build_reviewer_task` / `review_task_to_spec` |
| `state.py` | 新增 `PrReviewItem` / `PrReviewFinding` / `PrReviewResult` / `ReviewOpsState` |
| `utils.py` | 新增 review-queue 路径常量与工作区 helper |
| `orchestrator.py` | 新增 `--review-queue` / `--limit` 入口与 reviewer feed 路由 |
| `SKILL.md`、`README.md`、`CLAUDE.md` | PR Review Queue 文档与每日触发说明 |
| `tests/test_review_queue.py` | 新增 8 个单元测试 |

## 2026-08-17 — 测试字段分类与字段化引用知识库

为工作流引入 `core` / `distributed` / `graph` 三个测试字段，使引用知识与运行行为
可以按测试文件类型分域扩展。`core` 保持为默认字段，并继续使用根目录 `reference/`
作为默认知识库。

- **字段解析**：`utils.resolve_field()` 通过 `reference/distributed/test_list.txt` 与
  `reference/graph/test_list.txt` 精确路径匹配判定字段；未命中默认 `core`，同时命中
  多个非 core 列表时报歧义错误。
- **字段化工作区**：所有重构工作区改为 `agent_space/refactor/{field}/{file_name}/`；
  `RefactorState` / `AssessmentResult` 新增 `field` 并随 flow state 持久化。
- **非 core 基线**：非 core 字段暂无专属重构 profile，当前只执行
  import/符号清理，不进行 S1/S2/S3 分类、类拆分或设备改写；验证只跑
  syntax/test_count/class_structure/import/lint，最终评审为通用基线，
  本地测试门禁跳过。
- **Prompt 分域**：新增 `analyst_baseline.md` / `coder_baseline.md` /
  `checker_baseline.md`；`claude_code.py` 根据 ref_dir/workspace 自动选择 core
  或 baseline 模板，并在非 core prompt 中注入字段与 core 回退路径。
- **CI 工作区**：`orchestrator.py` 的 CI 检查路径同步使用字段化工作区。
- **测试**：新增 `tests/test_fields.py`（解析、重叠、字段化路径、规则、prompt、
  本地测试跳过），全套 46 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `utils.py` | 新增字段解析、字段化 reference/workspace 路径与 non-core 规则基线 |
| `state.py` | `AssessmentResult` / `RefactorState` 新增 `field` |
| `flow.py` | 字段解析、字段化 workspace、field-aware distribute/verify/local-test |
| `scripts/assess.py`、`scripts/verify.py`、`scripts/report.py` | 字段化 workspace、non-core 验证子集与报告字段 |
| `agent/claude_code.py` | field-aware analyst/coder/checker prompt 选择 |
| `agent/prompts/*_baseline.md` | 新增非 core 字段的 field-agnostic 基线 prompt |
| `orchestrator.py` | CI 工作区使用字段化路径 |
| `reference/distributed/test_list.txt`、`reference/graph/test_list.txt` | 字段路径清单迁移到字段目录 |
| `SKILL.md`、`CLAUDE.md`、`README.md` | 字段概念、目录布局、工作区与基线行为文档 |
| `tests/test_fields.py` | 新字段测试；同步更新旧工作区路径断言 |

## 2026-08-17 — 本地测试门禁（Phase 6.5）

在 Phase 6 最终评审之后、Phase 7 finalize 之前新增确定性本地测试门禁：默认在 CPU 上
运行整个重构后的测试文件（CUDA 可用时同一整文件运行自动覆盖 CUDA），解析 JUnit XML，
把 FAIL/ERROR 交给 coder 判断 `fixed`（refactor 导致）或 `deferred`（pre-existing/
environmental），重跑直到没有非预期失败（有界软失败）。

- **解释器解析**：`scripts/local_test.py` 先解析可用解释器——conda env（如
  `pytorch-dev-cpu`）、仓库内 venv，最后 `sys.executable`；可用
  `PYTORCH_TEST_REFACTOR_PYTHON` 覆盖，并用 `import torch` 验证候选。
- **整文件运行 + 解析**：`python test/<file> --use-pytest --junitxml=...` 单次运行即
  覆盖 CPU/CUDA；解析 JUnit XML 后 FAIL/ERROR 驱动修复，SKIP/xfail 记录，
  XPASS 记为 unexpected-success 不阻塞；整次运行 timeout/OOM/segfault/import 归为
  environmental，重试一次后继续。
- **修复循环**：`flow.py` 新增 Phase 6.5，运行 → 把失败转发给 coder 判断
  `fixed`/`deferred` → 重跑；`deferred_failures` 持久化并在后续轮次中排除；
  `MAX_RETRIES=3` 软失败。
- **状态与产物**：`state.py` 新增 `LocalTestResult`/`LocalTestFailure` 及
  `local_test`/`deferred_failures`/`test_sub_phase`/`test_retry_count`；工作区新增
  `local_test.json`。
- **适配器/编排**：`BaseAdapter.build_test_fix_task` + `claude_code.py` 实现；
  `orchestrator.py` 在 `--feed coder` 的 test 阶段解析 `verdicts` 并路由到
  `feed_local_test_fix_result`。
- **报告/文档/测试**：`report.py` 增加 Local Test 段落；`SKILL.md`/`CLAUDE.md` 更新
  phase 列表、工作区产物与 coder 回传格式；新增 `tests/test_local_test.py`（6 个），
  全套 37 个测试通过。实测 `test_tensor_creation_ops.py`：681 用例、587 通过、
  94 跳过、0 失败。

### 文件变更

| 文件 | 描述 |
|------|------|
| `scripts/local_test.py` | 新增确定性 runner（解释器解析、pytest+JUnit 运行、XML 解析） |
| `flow.py` | 新增 Phase 6.5 门禁与 coder 修复循环、`local_test` 持久化 |
| `state.py` | 新增 `LocalTestResult`/`LocalTestFailure` 及 `RefactorState` 字段 |
| `utils.py` | 新增 `LOCAL_TEST_FILE` 常量 |
| `agent/adapter.py`、`agent/claude_code.py` | 新增 `build_test_fix_task` |
| `orchestrator.py` | test 阶段 coder 回传路由 + verdicts 构建 |
| `scripts/report.py` | 新增 Local Test 摘要段落 |
| `SKILL.md`、`CLAUDE.md` | phase 列表、工作区产物、coder 回传格式文档 |
| `tests/test_local_test.py` | 门禁解析与修复循环测试 |

## 2026-08-16 — Codex 适配器修复：恢复子 agent 上下文传递

修复 Codex 运行环境下子 agent 收不到任务上下文的问题。旧的 Codex spec 使用
`send_input`/`resume_agent` 工具名，并同时为每个角色注入 `model` 覆盖值；当前
Codex 协作运行时改用 `spawn_agent`/`followup_task`/`wait_agent`，且全历史 fork
（`fork_turns: "all"`）不能接受 `model` 覆盖。两者叠加导致 spawn 出的 analyst 等
子 agent 缺少父上下文，返回"没有任务"。

- **spawn spec 重写**：改为 `task_name`/`message`/`fork_turns: "all"`，把超时移入
  `wait.timeout_ms`，不再输出 `prompt`/`timeout_ms`/`model`。
- **follow-up spec 重写**：`send_input`/`resume_agent` 改为 `followup_task`
  （`target`/`message`），fallback 重 spawn 同样使用全历史 fork 且不输出 `model`。
- **移除 Codex 每角色模型注入**：`_model_for`/`_with_model` 及 `DEFAULT_MODELS` 删除，
  `CodexAdapter` 继承父模型，`AgentTask.model` 仅保留给 Claude 路径。
- **回传说明与文档**：`completion_note` 和 `SKILL.md` 改为描述真实的 Codex 协作工具，
  并明确 `agent_id` 来自 `spawn_agent` 返回的 canonical task name（如 `/root/analyst`）。
- **测试**：更新 `tests/test_harness.py`/`tests/test_workflow.py` 断言，31 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/codex.py` | Codex spec 形态改为当前协作工具；移除每角色 model 注入 |
| `agent/adapter.py` | `model` 字段注释更新为可选覆盖 |
| `SKILL.md`、`CLAUDE.md` | Codex 工具名/循环/`agent_id` 说明更新 |
| `tests/test_harness.py`、`tests/test_workflow.py` | 更新 Codex spec 契约测试 |

## 2026-08-14 — Harness 插件化重构 + Codex 适配器

将工作流的 harness 依赖从"Claude Code 专属"重构为插件化架构：每个 harness（Claude Code、
Codex）是一个 `BaseAdapter` 实现，`orchestrator.py` 通过注册表按名字选择，所有 harness
特定逻辑（任务 spec 形态、回传 note、cron 策略、git 预检）都下沉到适配器内，编排层不再
出现任何 harness 分支。

- **接口扩展**：`agent/adapter.py` 的 `BaseAdapter` 从"仅构造 AgentTask"扩展为完整 harness
  策略——新增 `task_to_spec`/`ci_task_to_spec`/`ingest_task_to_spec`、`completion_note`、
  `ci_wait_on_complete`/`ci_done_next_steps`、`git_preflight`/`git_preflight_error`、
  `build_ruleset_editor_task`；`AgentTask` 新增 `model` 字段。
- **ClaudeCodeAdapter 行为不变**：原 `orchestrator.py` 中的 spec 发射、Write-tool note、
  CronCreate 策略、`~/.claude/settings.json` 预检逐字迁入 `agent/claude_code.py`，
  `--harness claude` 输出与旧版一致。
- **新增 CodexAdapter**（`agent/codex.py`）：`spawn_agent`/`send_input` spec 形态、
  `resume_agent` 恢复、每角色 model 默认值（`feedback_triage` 用 `deepseek-v4-flash`，其余
  `deepseek-v4-pro`）、基于 `sleep` 轮询的 cron 替代（`--ci-check --resume` 幂等）、
  fallback 重 spawn 重建完整 coder 角色提示词。
- **注册表 + 选择**：`agent/registry.py` 提供 `HARNESS_ADAPTERS` 与 `get_adapter()`；
  `orchestrator.py` 新增 `--harness {claude,codex}`（默认取 `PYTORCH_TEST_REFACTOR_HARNESS`，
  再默认 `claude`）。`_cmd()` 把 `--harness` 写进每个回传/轮询命令，跨进程 resume 自动重选
  同一 harness。
- **编排层去分支**：`orchestrator.py` 删除 `_task_to_spec`/`_ci_task_to_spec`/
  `_ingest_task_to_spec`/`_denied_git_ops`，改为 `flow.adapter`/`ci.adapter`/`ops.adapter`
  委托；`ingest_ops.py` 接受注入 adapter。
- **CI cron 重设计（Codex）**：无 CronCreate 时改为 `poll`（`poll_command`/`user_cron_line`），
  `--ci-check` 恒 `resume=True` 以在轮询间保持 `ci_state.json` 状态。
- **prompt 中性化**：`analyst.md`（Write/Read 措辞）与 `debugger.md`（Claude Code
  permissions）改为 harness 中性表述。
- **入口指引**：`SKILL.md` 增加"先判断自身 harness 再传 `--harness`"步骤，CI/ingest/resume
  命令示例同步补充 flag。
- **测试**：新增 `tests/test_harness.py`（14 个，覆盖两套适配器的 spec 形态/model 注入/
  fallback/note/cron/preflight/命令回传）与 `tests/test_workflow.py`（3 个，基于
  `tests/materials/` 快照做 schema 校验、跨进程 resume、assess→finalize 全流程回放）；
  全套 31 个测试通过。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/adapter.py` | `BaseAdapter` 扩展为完整 harness 接口；`AgentTask` +`model` |
| `agent/claude_code.py` | Claude 策略实现（spec/note/cron/preflight 迁入）；抽取 `_coder_prompt` |
| `agent/codex.py` | 新增 Codex 适配器（spec 形态、model 默认值、poll cron、respawn 提示词） |
| `agent/registry.py` | 新增 harness 注册表与 `get_adapter()` |
| `orchestrator.py` | `--harness` flag；委托化；`_cmd()`；`_rule_context_for()`；CI 恒 `resume=True` |
| `ingest_ops.py` | 接受注入 adapter |
| `SKILL.md` | 入口 harness 选择指引 + 命令示例补 flag |
| `agent/prompts/analyst.md`、`agent/prompts/debugger.md` | harness 中性措辞 |
| `tests/test_harness.py`、`tests/test_workflow.py`、`tests/materials/` | 契约测试 + 全流程回放测试/快照 |
| `docs/codex-harness-plan.md` | Codex 兼容性规格与实施计划（adversarial-review 产出） |

## 2026-08-13 — 确定性测试 linter 门禁（Phase 5）

将新增的 `scripts/linter.py`（AST 测试用例 linter）接入重构工作流，作为
Phase 4 coder 循环与 Phase 6 最终评审之间的硬门禁。linter 强制每个
`hw_classification` 的结构化契约（device 参数、实例化方式、`only_for`/`except_for`、
`@only*` 装饰器），现在是文件"完成"的权威定义。

- **Phase 5 `lint` 检查**：`verify.py` 导入 `check_file`，遇到任何 error 级别的lint 消息即失败，取代基于正则的 `_check_hw_classification`（H1）及其四个辅助函数。
- **硬门禁**：当 linter 报告错误时，`flow.py` 短路 Phase 6——合成 `ReviewFinding`（`category="lint"`、`coder_responsible="coder"`），进入修复循环，仅当 lint 干净后才启动 checker（最多 `MAX_RETRIES` 次，之后带着可见的失败继续进入评审）。
- **S3 契约对齐**：S3 类现在统一使用`instantiate_device_type_tests(only_for="<device>")` + `device` 参数；移除`utils.py`、`coder.md`、review skill 和 CLAUDE.md 策略表中的 plain-`TestCase`-带-`setUp`-guard 回退方案。
- **`@onlyNativeDeviceTypes*` 移除**：这些装饰器现已冗余并被移除（linter 会在ACCELERATOR 类上标记它们）；从所有 ruleset 文档的 KEEP 黑名单中剔除。
- **Checker 增强**：`checker.md` 和 review skill 现在镜像 linter 的结构化契约，使 AI 评审与确定性门禁保持一致。

### 文件变更

| 文件 | 描述 |
|------|------|
| `scripts/verify.py` | +`_check_lint`；移除 `_check_hw_classification` + 4 个辅助函数 |
| `flow.py` | lint 硬门禁 + 修复循环（`_collect_lint_errors`/`_enter_lint_fix`/`_advance_lint_gate`） |
| `state.py` | +`lint_gate_pending`、`lint_retry_count` |
| `utils.py` | `strategy_3` 不再提及 plain-TestCase 回退 |
| `agent/prompts/coder.md`、`analyst.md`、`checker.md` | S3 契约、KEEP 黑名单、linter 结构化规则 |
| `agent/skills/refactor-test-decoupling/SKILL.md`、`review-test-refactoring/SKILL.md` | S3 机制 + 命名、KEEP 黑名单、结构化规则 |
| `reference/classification_guide.md`、`CLAUDE.md`、`SKILL.md` | KEEP 黑名单 + S3 表 |

## 2026-08-13 — Reviewer feedback ingest (applied)

- **Minor** [185798-3615096416](https://github.com/pytorch/pytorch/pull/185798#discussion_r3615096416) — TEST_ACCELERATOR is a LazyVal not a bool, so replacing TEST_* in bool-type-checked decorators like serialTest raises AssertionError -- not yet documented in the ruleset. (target: coder.md)

## 2026-08-13 — MPS 安全规则例外：非 MPS 实例化类不要求 `@skipIfMPS`

`@onlyAccelerator` 只会在类确实被实例化到 MPS 时把测试暴露到 MPS。MPS 变体
只有在 `instantiate_device_type_tests` 传入 `allow_mps=True` 时才会创建
（`only_for`/`except_for` 单独设置不会启用 MPS）。若类未实例化到 MPS，测试
不可能运行在 MPS 上，此时追加 `@skipIfMPS` 无必要。

- **coder.md**：MPS safety 规则新增例外——类未实例化到 MPS（`instantiate_device_type_tests` 未传 `allow_mps=True`）时不要求 `@skipIfMPS`。
- **review-test-refactoring/SKILL.md**：MPS coverage safety 检查清单同步该例外。
- **verify.py**：`_check_skipifmps_coverage()` 新增 `_is_class_instantiated_for_mps()`——仅当方法所在类实例化到 MPS（`allow_mps=True` 且 `only_for`/`except_for` 未排除 MPS）才要求 `@skipIfMPS`；B3 dtype 安全检查的 MPS exposure 判定改为 `allow_mps=True` 存在（裸 `@onlyAccelerator` 不再视为 MPS exposure）。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/prompts/coder.md` | MPS safety 规则新增"非 MPS 实例化类不要求 `@skipIfMPS`"例外 |
| `agent/skills/review-test-refactoring/SKILL.md` | MPS coverage safety 检查清单同步例外 |
| `scripts/verify.py` | +`_is_class_instantiated_for_mps()`；`_check_skipifmps_coverage()` 与 B3 尊重例外 |

## 2026-08-13 — PR feedback ingest sidecar module

新增独立 sidecar 模块，自动从 @KarhouTam 已合并的 `[Test]` PR 中抓取 reviewer
反馈，分析并（经人工审批后）落成 ruleset 修改。

- **抓取**：`scripts/ingest.py` 通过 `gh api` 抓取已合并（`Merged` label）PR 的
  replied inline review comments + `claude[bot]` issue-comment 摘要。
- **两阶段分析**：triage（相关性 + 目标 layer + 去重）→ analyst（逐层 intent spec）。
- **审批流**：findings 写入 `agent_space/ingest/findings/PR-<n>.md`，人工勾选
  Approved/Rejected 后 `--apply-ingest` 落盘并追加 CHANGELOG。
- **触发**：`--ingest-feedback` 子命令 + 每日 durable cron。

## 2026-08-12 — CI 自动化权限修复（Auto 模式下 git push/commit 被拦截）

在 Claude Code Auto 模式下调用 CI 自动化（Phase 8）时，debugger agent 运行 `git commit` / `git push` 被权限系统拦截，修复循环无法推进。

### 问题回顾

1. **`mode=bypassPermissions` 不生效**：部分 harness 忽略 `Agent` 工具的 `mode` 参数，子 agent 继承父会话的权限模式（Auto），不会获得 bypass；且显式 `permissions.deny` 规则在任何权限模式下都优先于 allow/bypass。
2. **全局 deny 列表**：`~/.claude/settings.json` 的 `permissions.deny` 含 `Bash(git push *)` / `Bash(git commit *)`（git-guardrails 类技能写入），debugger 无法提交/推送修复。
3. **回传命令不匹配 allow 规则**：`echo '{json}' | python orchestrator.py --feed debugger` 是复合命令，Bash 权限匹配按整串前缀进行，无法匹配 `Bash(python *)`，在 Auto 模式下被自动拒绝。

### 根因

CI 自动化本质上需要 `git commit` + `git push` 来推送修复，而环境的全局 deny 规则与技能的回传指令（echo 管道）在 Auto 模式下均被权限系统拦截。

### 改进要点

- **orchestrator.py 新增 `--feed-file`**：回传结果改为写文件 + `python orchestrator.py ... --feed X --feed-file <path>`，命令是单一普通前缀，可匹配 `Bash(python *)`，绕开复合命令拦截。
- **git 权限预检**：`_denied_git_ops()` 读取 settings.json 检测 `git commit`/`git push` 是否被 deny；若被拒，在 spawn debugger 前 fail-fast 输出可操作的修复指引。
- **SKILL.md / ci-automation SKILL.md / debugger.md**：统一改为 `--feed-file` 回传，并记录权限要求与 deny 冲突的两种解法（移除 deny 或改为手动推送）。

### 文件变更

| 文件 | 描述 |
|------|------|
| `orchestrator.py` | +`--feed-file` 参数、`_read_feed()`、`_denied_git_ops()` 预检；on_complete 指令改为 --feed-file |
| `SKILL.md` | 回传指令改为 feed_file；CI 表格与说明更新 |
| `agent/skills/ci-automation/SKILL.md` | --feed-file 回传 + 权限 caveat + allowlist 说明 |
| `agent/prompts/debugger.md` | git 被拦截时的处理说明 |

## 2026-08-10 — S2 过度分类修复 + 导入源纠正 + 分类正确性审查

基于 `test_packed_sequence.py` 重构实战中发现的三类问题，事后复盘并修复。

### 问题回顾

重构 `test_packed_sequence.py` 时连续出现三个错误：

1. **S2 过度分类**：analyst 将原文件全部 11 个 `PackedSequenceTest` 测试分类为 S2，coder 机械添加 `device` 参数和 `instantiate_device_type_tests`。用户指出这些测试只是 `rnn_utils` 工具函数测试（`pad_sequence`、`pack_sequence` 等），在 CPU 和多设备上走相同代码路径，device 参数化毫无意义。最终回退为 GENERIC，仅将真正测试 device transfer 的 `test_to` 提取到 `PackedSequenceTestDevice`。

2. **错误导入源**：coder 将 `instantiate_device_type_tests` 加到 `common_utils` import 块中，但该符号实际定义在 `common_device_type`。运行时 `ImportError` 导致整个模块无法加载。checker 捕获后需额外一轮 fix→re-check。

3. **分类正确性无人审查**：per-rule checker 只验证规则是否正确应用（device 参数是否加了、测试数量是否匹配），不验证规则是否应该应用。Phase 6 full-file checker 也漏过了——它检查 `hw_classification` tag 是否匹配 instantiation 机制，但不质疑分类决策本身。最终用户手动纠正。

**根因**：S2 定义为"使用 device 但只用到通用 API"过于宽泛——创建 tensor 就触发，而创建 tensor 是几乎所有测试都会做的事。S1 应为默认，S2 需举证"device 参数化提供了 CPU 测试无法覆盖的测试价值"。

### 改进要点

- **analyst.md Task 4 重写**：S1 明确为**默认分类**（原文件无 device decorators 的测试优先归 S1）；S2 新增"举证责任"——必须指明测试在 device 上执行的 specific testing value；工具函数测试（`rnn_utils`、`pad_sequence`、`pack_sequence`、`F.pad`、`F.embedding` 等）显式归入 S1。
- **coder.md 策略指导**：strategy_2 章节首位新增 `instantiate_device_type_tests` 精确 import 语句（`from torch.testing._internal.common_device_type`），标注"NOT `common_utils`"警告。Refactoring Standards 新增"验证每个新增 import 符号存在"规则。
- **checker.md 审查点**：新增审查点 #8 "分类正确性"——验证 S2 class 确实测试了 device 相关行为；per-rule scope 新增 strategy_2 专项检查——标记 `device` 参数无实际使用的测试（强烈信号：不应 S2）。
- **SKILL.md**：三策略表 S1 列补充"包括 device-agnostic 工具逻辑测试"；S2 列补充"不能仅因测试创建 tensor 就归 S2"。orchestrator 循环新增"启动 analyst 前快速浏览文件"步骤——若原文件是普通 `TestCase` 且测试主体是工具函数，预估大部分为 S1，对 analyst 的批量 S2 分类保持质疑。

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/prompts/analyst.md` | Task 4 重写：S1 默认 + S2 举证责任 + 工具函数显式归 S1 |
| `agent/prompts/coder.md` | strategy_2 首位 +import 指导；Refactoring Standards +import 验证规则 |
| `agent/prompts/checker.md` | +审查点 #8 分类正确性；scope 模板 +strategy_2 专项检查 |
| `SKILL.md` | 三策略表 S1/S2 描述收紧；orchestrator 循环 +pre-analyst 浏览步骤 |

## 2026-08-04 — HardwareClassification 自动标注

基于社区 PR #190508 引入的 `HardwareClassification` enum（`torch.testing._internal.common_utils`），工作流现在自动为重构后的每个 test class 添加 `hw_classification` 类属性，使测试运行器可通过 `--hw-classification` 按硬件类别过滤执行。

### 改进要点

- **自动标注**：coder agent 在重构时自动为每个 class 添加 `hw_classification = HardwareClassification.XXX`，按策略映射：
  - S1 (CPU-only) → `HardwareClassification.GENERIC`（或 `CPU`，若使用 `instantiate_device_type_tests(only_for="cpu")` for `@ops`）
  - S2 (device-agnostic) → `HardwareClassification.ACCELERATOR`
  - S3 (device-specific) → `HardwareClassification.CUDA` / `MPS` / `XPU`（按设备）
- **验证检查 H1**：`verify.py` 新增 `_check_hw_classification()`，自动检测 import 是否存在、每个 TestCase 子类是否标注、标注值是否匹配 class 机制（通过 `instantiate_device_type_tests` 调用模式 + `setUp` guard + `device` 参数推断预期值）
- **全链路覆盖**：analyst → coder → checker → verify 四阶段均纳入 `hw_classification` 检查

### 文件变更

| 文件 | 描述 |
|------|------|
| `utils.py` | +`HW_CLASSIFICATION_IMPORT`, +`HW_CLASSIFICATION_MAP`, +`STRATEGY_TO_HW_CLASSIFICATION` |
| `state.py` | `NewClassSpec` +`hw_classification`; `AnalystReport` +`hw_classifications` |
| `CLAUDE.md` | 三策略表 +`hw_classification` 列 + import 说明 |
| `agent/prompts/coder.md` | +6 值标注要求（Refactoring Standards 章节）；每个策略指导 +`hw_classification` 精确值 |
| `agent/prompts/checker.md` | 审查点 #8：每个 class 必须标注正确 `HardwareClassification` |
| `agent/prompts/analyst.md` | JSON 输出 +`hw_classifications` 字段；`new_classes` +`hw_classification` |
| `agent/skills/refactor-test-decoupling/SKILL.md` | 所有策略代码示例 +`hw_classification`；每个策略 Steps +标注步骤；Pitfalls +1；Instantiation 表 +`hw_classification` 列 |
| `agent/skills/review-test-refactoring/SKILL.md` | 审查清单 #9：`HardwareClassification Tag`（import/存在性/正确性/字母序）；Pitfalls +3（Blocker 级） |
| `scripts/verify.py` | +`_check_hw_classification()` + 3 个 helper（`_find_test_classes_with_bodies`, `_extract_hw_classification`, `_infer_hw_classification`），启发式推断预期值 |
| `scripts/report.py` | 策略分配行追加 `hw_classification` 括号注释 |

### 数据来源

- PyTorch PR #190508 (`HardwareClassification` enum 定义，6 值)
- 社区落地 PRs: #191889, #191909, #191913 (import 风格、属性放置位置、per-category linter 规则)
- `tools/linter/adapters/hw_classification_linter.py` (PR #190173) — 每类约束规则

## 2026-07-31 ~ 08-03 — 工作流改进与全流程验证（test_reductions.py × PR #185881）

以合入 PR #185881（545b05f → 341a9a2）为 gold standard，两轮迭代改进后全流程评估。评估产物在 `eval_scratch/`。

> **结论**：工作流结构正确，瓶颈在分类精度。两轮改进后分类准确率 77% → 80%（+3pp），类拆分/MPS 安全/过期符号检测等 5 项满分通过。唯一差距 G6（`apply_` carve-out 缺失，6 个误分类），`analyst.md` 单点修复后预计 → ~100%。

### 改进要点

- **类拆分支持**：`state.py` +`NewClassSpec`，`analyst.md` +Task 7，`flow.py` 从 analyst 报告生成类提取任务。此前 0% 覆盖率。
- **@onlyCPU 分类启发式**：两轮迭代——第一轮 6 个增强启发式 + tiebreaker；第二轮修复 5 个可泛化差距（Scope Guard、三级决策、扩展 S1 指标、优先级规则、上下文线索），误分类率 23% → 预估 <5%。
- **MPS 安全规则**：`coder.md` 3 场景覆盖 + `verify.py` `_check_skipifmps_coverage()`。
- **类拆分验证**：`verify.py` `_check_class_split()`。
- **Helper 重构 + 过期符号**：`coder.md` helper 重构指导，`analyst.md` stale_import → stale_symbol，`verify.py` `_STALE_SYMBOLS`。

### 全流程验证（08-03）

155 个独立测试，整体准确率 **80.0%** (24/30)。S1 F1: 0.80，S2 F1: 0.80。

**✅ 满分 (5/5)**：过期符号 100%、白名单/黑名单 100%、类拆分正确、测试计数 155、S3 假阳性 0。

**🔴 G6**：`apply_` 调用链被误判为 numpy-bound → S1，实际可机械替换为 `torch.empty` + `.copy_()` → S2。影响 6 个 `test_*_dim` 测试，涟漪传导至 P3-P7。tiebreaker tier 1 新增 `apply_` carve-out 修复。

**🟡 次要**：评估指南 gold label 一处勘误；`assess.py` 测试计数无缩进感知；`verify.py` `_check_skipifmps_coverage` 依赖 `git show HEAD` 可能在重构后失效；`flow.py` 单 coder 处理 4110 行文件存在上下文压力。

### 文件变更

| 文件 | 变更 |
|------|------|
| `agent/prompts/analyst.md` | +Task 7, +6 @onlyCPU 启发式, +tiebreaker, +Scope Guard, +扩展 S1 #4, +优先级规则, +三级决策, +上下文线索, +`apply_` carve-out, stale_import→stale_symbol |
| `agent/prompts/coder.md` | +MPS 安全 3 场景, +类提取指导, +helper 函数重构 |
| `state.py` | +`NewClassSpec`; `AnalystReport` +`new_classes` +`onlycpu_evaluations` |
| `flow.py` | `_phase_distribute` 类提取; `_finding_matches_rule` 更新 |
| `scripts/verify.py` | +`_check_class_split()`, +`_check_skipifmps_coverage()`, +`_STALE_SYMBOLS` |

## 2026-07-28 — Workflow Improvements from Reviewer Feedback

从 10 个 PyTorch test refactoring PR 的 reviewer 反馈中提取 17 项改进（fffrog + albanD + others）。

### 🔴 阻塞级修复 (4)

- **B1 — `@dtypes` 折叠语义变更**：coder 在 S1 转换时将 `@dtypes` + `@unittest.expectedFailure` 折叠为 for 循环，丢失了 per-dtype xfail 独立性。coder.md 增加 `@parametrize` 转换指导，verify.py 新增 `_check_dtype_integrity()` 检测。
- **B2 — Import 重组导致 ImportError**：coder 将符号从 `common_device_type` 错误移到 `common_dtype`，整个测试文件加载失败。verify.py 用完整 Python import 替换 `py_compile` 语法检查。
- **B3 — MPS dtype 兼容性**：`@onlyCUDA` → `@onlyAccelerator` 或 `allow_mps=True` 后 float64/complex128 在 MPS 不支持。采用保守策略：首次覆盖 MPS 默认加 `@skipIfMPS`。
- **B4 — `current_device_index()` 类型不匹配**：返回 `int` 但和字符串比较（`int == str` 永远 False），导致合入后 revert。coder.md 新增 HIGH RISK API 警告，verify.py 新增 `_check_accelerator_type_safety()`。

### 🟠 重要修复 (9)

- **M1 — `@onlyCPU` 全流水线修复**（4 PRs，最高频）：`@onlyCPU` 从 ENLARGE → REMOVE（改为 device-agnostic）；每个 `@onlyCPU` 测试 MUST 单独评估。跨越 5 个文件协调修改（SKILL.md、coder.md、analyst.md、verify.py、review SKILL.md）。
- **M2 — Dynamo CI 文件一致更新**：coder.md 明确要求 BOTH `dynamo_skips/` AND `dynamo_expected_failures/` 必须更新，禁止用 `@unittest.skip` 掩盖 CI 失败。
- **M3 — 白名单扩大约束**：`@onlyCUDA` → `@onlyAccelerator` 仅当逻辑真正设备无关才扩大。测试无限制则移除，后端特定行为（NaN、确定性、精度）则保留 `@onlyCUDA`。
- **M4 — S3 分类/实例化重写**：S3 永远不用 `instantiate_device_type_tests`，改用 `TestCase` + `setUp` 守卫，命名 `TestFooOnCUDA`。修复 `if device_type == "cuda"` 被误分类为 S3 的问题。
- **M5 — Review checklist 补充 4 项**：重复测试体检测、残留 `TEST_CUDA` 检测、`@skipIfMPS` 无 `device` 参数警告、S2 类中残留 `torch.cuda.*` 检测。
- **M6 — 禁止新增 device_type/device 参数**：应从已有张量或测试参数推导，不新增冗余参数。
- **M7 — `@onlyNativeDeviceTypes` 与 `@onlyAccelerator` 不可互换**：前者包含 CPU，后者不包含。devive_api_catalog.yaml 新增 decorator_classification 章节，文档化为"不动它"。
- **M8 — 混合设备测试处理**：跨设备错误处理测试保留 CPU 张量显式声明，accelerator 张量用 `device` 参数。
- **M9 — 覆盖率保留检测**：verify.py 新增 `_check_coverage_preservation()`，对比 refactoring 前后 per-method 装饰器集合，装饰器范围扩大时发出警告。

### 🟡 次要修复 (4)

- **m1**：S2 类中 `_cuda` 后缀方法名/变量名检测
- **m2**：`device == "xpu"` → `device.type == "xpu"` 指导
- **m3**：移除 `@onlyNativeDeviceTypes` 前检查 dtype 兼容性
- **m4**：`flow.py` 新增 PR diff 大小估算及 500 行警告

### 文件变更

| 文件 | 描述 |
|------|------|
| `agent/prompts/coder.md` | +11 条 coder 指导 (B1-B4, M1-M4, M6, M8, m2) |
| `agent/prompts/analyst.md` | M1: `@onlyCPU` 强制逐测试审计 + `onlycpu_evaluations` 输出 |
| `scripts/verify.py` | +3 个新检查函数，+7 个已有检查增强，py_compile → 完整 import |
| `agent/skills/refactor-test-decoupling/SKILL.md` | M1/M3/M4/M6/M7/M8 共 6 处方法论修改 |
| `agent/skills/review-test-refactoring/SKILL.md` | B3/B4/M1/M3/M4/M5/m1/m3 共 8 处审查清单补充 |
| `CLAUDE.md` | S3 策略表更新 + 分类规则补充 |
| `reference/device_api_catalog.yaml` | 新增 `decorator_classification` 章节 |
| `reference/classification_guide.md` | `@onlyNativeDeviceTypes` 警告 + S3 分类规则 |
| `flow.py` + `scripts/logger.py` | PR scope 估算及警告 + `RefactorLogger.warning()` 方法 |

### 数据来源

基于以下 10 个 PR 的 review comments 分析：
#188130, #188043, #185802, #185798, #185699, #187926, #186352, #186351, #185881, #185797
