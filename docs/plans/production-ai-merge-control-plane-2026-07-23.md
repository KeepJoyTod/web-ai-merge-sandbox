# 生产级 AI Merge Control Plane：目标、规格与实施计划

日期：2026-07-23
状态：待目标仓库/组织审批后实施

## 1. 最终目标

交付一个 GitHub 原生的 AI Merge Control Plane，用于将 `right` 分支合入 `left` 分支：固定真实 `base / left / right` 三方输入，生成受限 AI 候选，隔离验证候选并通过 Code Owner、ruleset 和 merge queue 决定是否放行。

系统的生产目标不是“AI 自动合并所有冲突”，而是：

1. 对任意合并请求给出可审计的 `candidate` 或 `abstain`。
2. AI 候选默认仅作为 patch/artifact 发布。若组织批准 bot fork，候选只能写入 bot fork 中隔离的 `ai-merge/*` 分支，不能直接写入上游默认分支、用户分支或改变分支保护。
3. 建议模式可用于生产 PR；受控自动接受仅限 policy 显式定义的 R0，且以历史回放、影子运行、人工抽检和组织批准为前置条件。
4. R1 及以上风险必须保留人工/Code Owner 决策；R2/R3 永不由 AI 自动合并。

## 2. 非目标

- 不承诺跨仓库、跨语言或所有冲突类型的固定正确率。
- 不把 Git `clean`、模型置信度、文本相似度、一次 build/test 成功或 `skipped`/`neutral` 状态当作正确性证明。
- 不在带模型 secret 的 job 中 checkout、构建或执行不可信 PR 代码。
- 不让 AI 进行 approve、修改 ruleset、关闭检查、推送默认分支或绕过人工审批。
- v1 不建设网页控制台；GitHub Checks、PR 评论、artifact 和审计导出是操作界面。

## 3. 已知条件与待确认项

- `verified`：本探索仓库已有 Python `ai_merge_bundle`、基础/安全测试、合并证据文档与 GitHub Actions 闭环计划。
- `unknown`：目标仓库、默认分支、GitHub Enterprise/Cloud、模型网关、合规数据范围、现有 CI 命令、CODEOWNERS、ruleset、merge queue 和管理员权限。
- `inference`：使用 Python 3.12、标准库优先、GitHub Actions、TOML policy 和组织批准的 OpenAI-compatible 模型网关；实施 Part 0 时以真实仓库替换或确认这些假设。

用户/组织必须在写入 GitHub 前批准：目标仓库列表、允许发送给模型的文件范围、模型数据保留条款、GitHub App 权限、R0 allowlist、required checks、审批与例外策略。

## 4. 生产架构

```mermaid
flowchart LR
  PR["PR: right -> left"] --> E["Evidence collector\n固定 B/L/R 与策略"]
  E --> P["Proposal worker\nAI candidate 或 abstain"]
  P --> V["Unprivileged verifier\nworktree + checks"]
  V --> C["Candidate branch / draft PR\n仅内部仓库"]
  C --> H["Code Owner + ruleset"]
  H --> Q["merge_group\n最终 SHA 重验"]
  Q --> G["ai-merge-gate\n显式 success 或 fail"]
```

### 4.3 Synthetic candidate PR 语义

candidate branch 不是对原 PR 的附加提交，而是唯一的 synthetic resolution PR：以精确 `left` 为父，内容为 verifier 计算的 `left -> observed_result_tree`。candidate PR 必须链接原 PR、B/L/R、evidence/candidate/verification digest 和 policy revision。

创建 candidate PR 后，控制器在原 PR 发布 required check `ai-merge-original-superseded=failure`，使原 PR 不能入 merge queue；maintainer 必须选择关闭原 PR 或取消 candidate，二者不能同时拥有成功 gate。candidate PR 合并/关闭后，该关联状态必须审计。管理员绕过属于 hard-stop 事件，不能由控制器静默恢复。

### 4.1 GitHub 事件与权限

| 工作流 | 触发 | 权限 | 可执行内容 | 结果 |
|---|---|---|---|---|
| `ai-merge-evidence` | `pull_request`、`merge_group` | `contents: read`、`pull-requests: read` | 仅受信任 base revision 的采集器与 Git plumbing | 已签名/哈希化 evidence artifact |
| `ai-merge-proposal` | `workflow_run`（evidence 成功）或受控 dispatch | 最小 `contents: read`；仅 comment 所需 `pull-requests: write` | 受信任 base revision；严禁执行 artifact/PR 代码 | schema 合格 candidate 或 abstain artifact |
| `ai-merge-verify` | proposal artifact | `contents: read`，不注入模型/生产 secret | candidate、PR 和合并后的不可信代码仅在隔离 runner 中执行 | candidate tree、checks、SARIF/JUnit 摘要 |
| `ai-merge-candidate-branch` | maintainer 明确触发且 verify 成功 | 仅 bot fork 的写权限 | 受控 Git 写入，不读取模型 secret | synthetic draft candidate PR |
| `ai-merge-queue-verify` | `merge_group` | `contents: read`，不注入模型/生产 secret | 精确 queue SHA 的不可信代码只在隔离 runner 中执行 | 最终 SHA 的 build/test/security 报告 |
| `ai-merge-gate` | `merge_group` | `checks: write` 与只读元数据 | 受信任 gate 代码，不执行候选代码 | 唯一 required check |

所有第三方 Actions 固定到完整 commit SHA；所有 shell 参数使用文件、参数数组或 JSON，不把 PR/AI 文本拼接成 shell。

### 4.2 信任边界

1. PR 标题、正文、提交信息、代码、diff、artifact、模型输出和外部 issue 均是不可信数据。artifact 自带 hash 不能证明其来自可信 producer。
2. fork PR 只允许无 secret evidence；禁止进入带模型 secret 的 proposal、candidate writer 和自动接受。特权 proposal 按精确 OID 重新采集并复算 evidence，上传 artifact 仅作诊断输入；它必须校验 source workflow ID、event、repo、B/L/R SHA、run/attempt 和 conclusion，并对 artifact 限大小、条目、路径和安全解压。
3. 模型 API key 只在 proposal worker 注入；该 worker 只 checkout 受信任 base revision，不能 checkout 或执行 PR/candidate/artifact 代码。模型 endpoint、TLS、header、重定向、tools 与请求预算固定在受信任配置，不能受 PR/artifact/model 文本控制。
4. verifier 的取数阶段与执行阶段隔离：checkout 使用 `persist-credentials: false`，清除 remote/extraheader，执行子进程没有 `GITHUB_TOKEN`。使用一次性 sandbox runner、默认拒绝网络、最小挂载、CPU/memory/time/output 上限；不能满足这些条件时不得执行不可信代码。
5. GitHub App 写权限在上游仓库中不能天然限制为 ref prefix。v1 只发布 patch/artifact；启用 candidate branch 时，写权限限定在 bot fork/专用候选仓库，upstream ruleset 无 App/admin bypass，并增加 API ref-prefix guard、审计和告警。
6. `merge_group.head_sha` 与 candidate 的 preimage 不同则所有旧 candidate、验证和审批失效。`ai-merge-queue-verify` 必须在该 SHA 重新运行 build/test/security，gate 只能消费对应 `MergeGroupVerification`。

## 5. 核心数据契约

### 5.1 `EvidenceManifest`

必须包含：schema version、repository identity、Git object format、Git version、唯一 base commit/tree、left commit/tree、right commit/tree、双侧变更、策略/config/attributes 摘要、intent digest、排除项、artifact SHA-256、source workflow run ID/attempt、可信 producer identity/provenance、生成时间与 policy digest。支持时使用 GitHub artifact attestation/OIDC 等等价 provenance；不支持时每个特权 consumer 必须从精确 OID 重新采集并比较 digest，不能信任上传 artifact。

多个最佳 merge base、shallow/promisor/replace/graft/source-alternate、无法读取对象、敏感路径、无法识别的属性/driver 或 ref 漂移默认 fail-closed。

### 5.2 `IntentRecord`

字段：schema version、覆盖 B/L/R OID/tree、`goal`、`must_preserve`、`must_change`、`combined_invariants`、`acceptance_checks`、`unknowns`、`known_risks`、canonical intent SHA-256、policy digest、可信审批来源、两侧 owner attestation、创建/失效时间。

`unknowns` 非空、owner 不完整、OID/digest 不一致或审核过期时，仅允许 `abstain`/人工。

### 5.3 `CandidateRecord`

顶层仅允许 `decision=candidate|abstain`。

- `candidate`：B/L/R commit/tree、`preimage_tree`（left tree）、模型可选的 `claimed_result_tree`、canonical patch format/SHA-256/bytes、路径闭包、evidence manifest digest、intent digest、policy digest、artifact provenance、模型/prompt/retriever version、声明不变量、每项变更处置、证据引用、必跑检查、风险与未知项。模型声明不是权威；verifier 是唯一写入 `observed_result_tree` 的组件，二者不一致即失败。
- `abstain`：机器可读 `reason_code`、证据引用、所需 owner/上下文；`needs_owner` 是 reason code，不是新 decision 枚举。

每条证据引用包含 artifact path/SHA-256、side、commit/tree、repo-relative path 和 line/blob range；验证器拒绝范围外或无法复算的引用。

### 5.4 `VerificationReport` 与 `GateDecision`

`VerificationReport` 包含 candidate/claimed/observed result tree、patch digest、每个 check 的命令/镜像/依赖锁/服务假件/网络权限/输入/输出摘要、flaky 判定、状态、可信发布者、开始/结束时间、SARIF/JUnit artifact digest、重现命令和 release ID。`MergeGroupVerification` 使用相同格式，但唯一对象是 `merge_group.head_sha`。

`GateDecision` 只能在精确 `merge_group.head_sha`、全部 required check 来自可信发布者并显式 `success`、审批有效、无 hard-stop 时为 `success`；`skipped`、`neutral`、缺失、过期、未知发布者、超时均为非成功。

## 6. 目标代码结构

以下为平台仓库结构；若在当前仓库实现，保留 `ai_merge_bundle/` 的已验证采集能力，新增模块不得继续堆入单一 `builder.py`。

```text
ai_merge_platform/
  contracts/       # manifest/intent/candidate/report 的 dataclass 与 JSON 校验
  policy/          # TOML policy、风险分类、allow/deny、stop conditions
  git/             # 固定 ref、三方证据、patch/tree、临时 worktree
  evidence/        # artifact 生成、哈希、敏感内容处理
  model/           # provider adapter、prompt、budget、结构化输出解析
  verify/          # patch 应用、命令适配器、check 汇总、SARIF/JUnit
  github/          # event 解析、artifact、Checks、评论、候选分支、App client
  audit/           # release ID、JSONL/导出、指标与回放记录
  cli/             # 本地影子运行与维护命令
.github/
  workflows/       # evidence/proposal/verify/candidate-branch/gate
  ai-merge-policy.toml
tests/
  unit/ integration/ security/ fixtures/ actions/
docs/
  runbooks/ contracts/ plans/
```

每个模块只暴露小接口：`collect_evidence`、`classify_risk`、`propose`、`verify_candidate`、`publish_candidate_branch`、`evaluate_gate`。不得让 GitHub、模型或 shell 调用渗透到 domain/contract 层。

## 7. 逐 Part 实施任务

### Part 0：目标仓库规格与治理冻结

范围：读取目标仓库的 Actions、ruleset、CODEOWNERS、CI、依赖、数据边界和分支策略，编写 ADR 与 `ai-merge-policy.toml` 初稿。

验收：R0-R3 路径规则、命令适配表、owner/例外/停用责任人与模型数据边界均获得书面批准；未批准时只能实现本地/影子模式。

验证：只读仓库审计与一份低风险 PR 的人工分类演练。

推荐模型：`Sol`，因为需要冻结高风险权限、合规和自动化边界。

### Part 1：领域契约与纯策略引擎

范围：实现上述四个版本化 record、严格 JSON 编解码、digest、release ID、TOML policy 和 risk/stop 决策；无 GitHub/模型网络调用。

验收：未知字段、版本不兼容、OID/digest 不匹配、范围外路径、未定义风险类别和 `needs_owner` 顶层 decision 均被拒绝。

验证：`py -3.12 -m unittest discover -s tests/unit -v`；property-style 夹具覆盖合法/非法契约。

推荐模型：`Terra`，因为接口已清楚，重点是可测试的领域实现。

### Part 2：三方证据与 intent 绑定

范围：从现有 `ai_merge_bundle` 提取或复用 Git 证据能力，生成可重放 `EvidenceManifest`、安全 snapshot/diff 与 owner 绑定的 `IntentRecord`；新增版本化依赖上下文采集和 candidate-eligibility 契约。现有 bundle v1 仍是 analysis-only 证据适配器，缺少依赖上下文时模型必须 abstain。

验收：B/L/R、tree、策略、attributes、artifact hash 和 intent digest 可独立复算；multiple merge base、敏感文件、ref 漂移与不完整 intent 均 fail-closed。

验证：临时 Git fixture 覆盖 clean/conflict、rename/delete、binary/LFS、路径筛选、恶意 Git 配置、intent Unicode secret 和异常清理。

推荐模型：`Terra`，因为是现有采集能力的模块化整合与安全回归。

### Checkpoint 1：本地影子证据

仅用本地临时仓库和 fake intent 生成 evidence；不调用模型、不写 GitHub、不执行目标仓库业务命令。

### Part 3：模型 adapter 与受限候选生成

范围：实现 provider-neutral HTTPS adapter、token/context budget、prompt 分层、结构化 JSON 输出解析、candidate patch 预检查、prompt injection 数据隔离和 `abstain`。

验收：模型不可达、输出截断、无效 JSON、无效 patch、超预算、范围外变更、未绑定 evidence/intent/policy 或任何未决 unknown 均返回 `abstain`，不产生候选分支。

验证：fake model server 覆盖正常候选、注入文本、截断、429/5xx、延迟、非法 JSON 和重复 request；不得使用真实模型密钥。

推荐模型：`Terra`，因为实现集中在明确的 adapter、parser 和失败处理。

### Part 4：隔离 candidate executor 与验证适配器

范围：在临时 detached worktree 从 `preimage_tree` 应用 canonical patch，重算 `observed_result_tree`，运行 policy 声明的 parser/format/build/type/test/security 命令，输出 `VerificationReport`。命令适配表必须为每项 check 固定容器镜像 digest、依赖锁、服务假件、网络权限、timeout、输出上限、flaky 规则、所证明的不变量和适用风险等级。

验收：candidate 无法应用、tree 不匹配、命令超时、输出过大、flaky、缺检查、非零退出、SARIF 高风险、secret、范围外写入或网络/权限异常均为 verify fail。

验证：fake command adapter、真实小型 fixture、恶意 patch、逃逸路径、超时和不可重现 fixture；runner 无模型/生产 secret。

推荐模型：`Terra`，因为需要把 Git、进程和测试产物可靠编排。

### Checkpoint 2：端到端本地建议模式

使用 fake model + fixture 完整跑 evidence -> candidate/abstain -> verify；assert AI 无法写 ref、无法改变原 worktree/index/objects，且每个 report 身份可复算。

### Part 5：GitHub Actions 与 GitHub App 适配

范围：实现六个固定 SHA Actions workflow、event parsers、artifact handoff、Checks/评论、bot-fork candidate branch writer、fork PR 保护和 actions/reusable workflow/container digest pinning。

验收：fork PR 不获得模型 secret/写 token且不能进入 proposal/writer；proposal worker 从受信任 base checkout 启动、重采集精确 OID evidence且不执行 PR/artifact；candidate branch 仅在 internal PR、maintainer dispatch、verify 成功和 bot fork 可用时创建，否则退化为 patch artifact；所有 Actions/reusable workflow/container image 均固定 digest。

验证：action fixture/static assertions、GitHub API fake server、权限矩阵单测，以及专用 sandbox repository 的手工 staging（需用户授权后才可访问 GitHub）。

推荐模型：`Sol`，因为 GitHub 事件、token、artifact 与写分支权限是高风险边界。

### Part 6：ruleset、Code Owner 与 merge queue gate

范围：实现 `ai-merge-queue-verify` 和 `ai-merge-gate`：前者在最终 queue SHA 执行 build/test/security，后者聚合该 SHA 的显式结果、审批失效、可信发布者与 hard/quality stop；编写管理员配置 runbook。

验收：任何 SHA 变化、stale result、`skipped`/`neutral`、未知发布者、审批过期、缺 code scanning、gate 绕过或审计断链均非 success；gate 的默认 `permissions: {}`，仅受信任 job 有 `checks: write`，且 ruleset 可验证 App ID/required workflow、无 App/admin bypass；只接受最终 queue SHA 对应的 `MergeGroupVerification`。

验证：fake GitHub event 套件与 sandbox repository 故障注入；实际启用 branch protection/ruleset 前需组织管理员逐项批准。

推荐模型：`Sol`，因为生产放行语义和旁路防护必须审慎实现。

### Part 7：回放、红队与可观测性

范围：构造按语言/风险/冲突类型分层的历史 merge replay，记录 auto-eligible、candidate、人工结果、oracle、7/30 天回归、成本与 p95；红队测试注入、secret、恶意 diff、status spoof、artifact tamper 和 queue shift。

验收：回放按仓库和时间切分，private holdout 不进入 prompt/retrieval/tuning；去重 fork/复制/生成代码，人工 resolution 不是唯一真值。oracle 标注支持 correct/incorrect/uncertain/multiple-valid，双人独立标注与仲裁；报告 oracle coverage 分母，以及 `ort+人工`、`ort+确定性门禁`、always-abstain 基线。每个 release ID 单独出具报告；指标包含 precision、严重度加权 false accept、coverage、abstain、误拒、验证覆盖、延迟、成本和 regression escape；不以文本 match 代替 oracle。

验证：`py -3.12 -m unittest discover -s tests -v` 加受控历史 replay；真实仓库回放只读且经仓库 owner 批准。

推荐模型：`Luna`，因为分桶、报表与大量 fixture 执行规则稳定；高风险解读交给 Part 8。

### Part 8：生产影子、建议、R0 canary 与运维

范围：按 release ID 分阶段启用可机器判定的 `disabled | shadow | advisory | r0_canary` 状态；提供单一权威 policy revision、kill switch、runbook、告警、抽检、复盘、revert/hotfix 协调和 cohort 重置。

验收：默认 production mode 为 `disabled`；启用后先为 `shadow`，自动接受开关默认关。每个 workflow/gate 在写入或放行前重读带版本的 mode 并绑定 policy revision。任何模型/prompt/retriever/Git/runner/action/policy/命令镜像变化创建新 cohort 并回到 shadow。hard-stop 原子切至 disabled、取消/阻断在飞 branch writer、关闭或标记未合并 candidate PR、使 queue 结果失效、告警并创建 incident；quality-stop 退回建议模式。

验证：policy 必填每风险/语言/冲突桶样本、最大 cohort/比例、观察窗口、严重度权重、95% 单侧方法、oracle coverage 下限、漂移阈值、抽检 SLA、hard/quality stop 动作与恢复双人批准。对 proposal/verify/branch-write/merge_group 各阶段注入 hard-stop，观察无新自动接受。在批准的 sandbox/低风险仓库完成 canary；每次 auto-accept 在 policy SLA 内由非作者、非候选生成者复核。没有代表性 oracle、样本量或组织签字时，禁止开启自动接受。

推荐模型：`Sol`，因为上线阈值、事故响应和风险接受属于最终质量关。

## 8. 依赖图与并行策略

```text
Part 0 -> Part 1 -> Part 2 -> Part 3 -> Part 4 -> Part 5 -> Part 6 -> Part 8
                                      \-> Part 7 -----------/
```

可并行：Part 1 的 policy/contract 测试与 Part 2 fixture；Part 4 verifier 与 Part 3 fake-model 测试；Part 7 replay fixture 在 Part 4 接口冻结后。

必须串行：Part 0 治理批准；Part 5 GitHub 写权限；Part 6 ruleset/gate；Part 8 自动接受。任何共享 contract 变化先更新 contract tests，再并行下游实现。

## 9. 生产验收标准

建议模式可进入生产的最低条件：

- 所有 Part 1-6 单元/集成/安全测试通过，且在 sandbox GitHub repository 实际观察到 evidence、abstain、candidate、verify fail/success、候选 PR 和 queue gate 行为。
- fork PR、prompt injection、artifact tamper、恶意 patch、stale SHA、status spoof、`skipped`/`neutral`、权限泄露和 queue shift 均有失败闭合测试。
- 组织确认模型数据处理、artifact 保留、on-call、Code Owner、ruleset、App 权限和 kill switch。

R0 自动接受额外条件：

- 仅命中版本化 R0 allowlist，且不含 workflow、配置、依赖锁、权限、生成器输入或未知变更。
- 固定 release ID 下完成预注册历史回放和影子/建议期；按 policy 的独立 oracle、严重度权重、95% 单侧上界、样本/覆盖/漂移阈值满足后，由安全、CI、代码 owner 共同批准。
- 每个 auto-accept 有最终 merge_group SHA 的新鲜验证和审计记录；任一 hard-stop 立即禁用。

## 10. 工作包与协作记录

- `platform_contract_reviewer`：只读审查数据契约、模块边界、candidate branch 语义和现有 evidence bundle 的兼容路径；允许修改：无；验收：提出带证据的 fail-closed 缺口。
- `github_workflow_security_reviewer`：只读审查事件链、fork、artifact、token、GitHub App、ruleset 和 merge_group 安全模型；允许修改：无；验收：提出带证据的权限/旁路缺口。
- `production_readiness_reviewer`：只读审查测试、回放、指标、canary、kill switch 和 runbook；允许修改：无；验收：提出可判定的准入/停止条件。
- 主 Agent 独占本计划文件，负责公共架构、工作包整合、冲突处理和最终验证。
- 每个回传必须包含：已读证据、建议、实际命令与观察、未解决风险，以及 `inference`/`unverified`/`unknown` 标签。子 Agent 回传不是验证结论，主 Agent 必须独立核验。

## 11. Codex 执行顺序

1. 先完成 Part 0 并请求人类批准规格；不得跳到 GitHub App、secret 或 ruleset 写入。
2. 按 Part 1-4 的本地可测纵向切片实施，每切片运行目标测试。
3. 使用 sandbox repository 实施 Part 5-6；真实 GitHub 写入前展示 workflow、App 权限、目标仓库、PR/branch 和操作数量并获取明确批准。
4. Part 7 只读回放后，以 shadow 模式部署 Part 8；任何未知或证据不足保留人工处理。

## 12. 实施前输入清单

1. 目标 GitHub 仓库/组织、默认分支、GitHub Cloud 或 Enterprise 版本。
2. 技术栈、构建/测试/安全命令、测试服务依赖、最大 CI 时间和 flaky 规则。
3. 模型网关 URL/协议、可发送数据范围、模型保留政策、secret 管理位置和故障预算。
4. CODEOWNERS、R0-R3 路径分类、审批人数、管理员绕过/紧急变更政策。
5. 是否允许 GitHub App 创建 `ai-merge/*` draft PR；若允许，App 的仓库列表和最小权限。
6. merge queue/ruleset/required checks/status publisher 的管理员操作授权。

## 13. 执行波次与文件所有权

### Wave 1：Part 1 本地基础（当前授权）

- `contract_test_author`：目标：先为 `EvidenceManifest`、`IntentAttestation`、`CandidateRecord` 和 `VerificationReport` 编写失败的行为测试。独占文件：`tests/unit/test_platform_contracts.py`。产物：标准库 `unittest` 契约测试。依赖：本计划第 5 节。验收命令：`py -3.12 -m unittest tests/unit/test_platform_contracts.py -v`，预期在实现前失败、实现后通过。不得修改生产代码。
- `contract_implementer`：目标：实现版本化契约、canonical JSON/digest 和 fail-closed 校验。独占文件：`ai_merge_platform/contracts/**`。产物：纯 Python domain 模块。依赖：`contract_test_author` 的失败测试；不得修改测试或 policy。验收命令：`py -3.12 -m unittest tests/unit/test_platform_contracts.py -v`。测试失败原因不明确时暂停并回传。
- `policy_implementer`：目标：实现 TOML policy 加载、运行模式状态机及 hard/quality stop 的纯函数校验。独占文件：`ai_merge_platform/policy/**`、`tests/unit/test_platform_policy.py`。产物：无网络/无 GitHub 依赖的 policy 模块与单元测试。依赖：本计划第 7、8 节；不得修改 contracts。验收命令：`py -3.12 -m unittest tests/unit/test_platform_policy.py -v`。先写失败测试，再实现最小通过版本。
- `evidence_migration_reviewer`：目标：只读盘点现有 `ai_merge_bundle` 与 Part 2 的差距，给出不破坏 v1 analysis-only 行为的迁移边界。允许修改文件：无。产物：路径/行号建议和 Part 2 前置测试清单。依赖：现有 bundle 和本计划。验收：只读 `rg`/文件检查；不得运行或修改外部仓库。
- 主 Agent：独占 `ai_merge_platform/__init__.py`、`ai_merge_platform/errors.py`、`tests/unit/__init__.py`、本计划和跨模块集成。负责在子交付后检查证据、处理契约冲突、运行全套测试并决定 Wave 2 是否开始。

所有 Agent 回传必须包含：已读证据、已改文件、实际命令与观察、未解决风险，以及 `inference`、`unverified` 或 `unknown` 标签。主 Agent 不将回传直接视为验证结论。

### Wave 2：Part 2-4（仅 Wave 1 通过后）

- Wave 1 `verified`：`tests/unit` 汇总 23/23 通过，contracts/policy 模块可编译；该证据只覆盖本地纯函数，不代表 GitHub/生产就绪。
- `evidence_adapter_implementer`：目标：实现 v1 bundle 到新 `EvidenceManifest` 的只读适配器和 provenance/must-abstain 映射。独占文件：`ai_merge_platform/evidence/**`、`tests/integration/test_platform_evidence_adapter.py`。验收：对篡改/缺 provenance/`must_abstain`/三方身份不一致均 fail-closed；不得修改 `ai_merge_bundle/**`。
- `eligibility_implementer`：目标：实现依赖上下文、范围完整性和 preflight 等输入到 candidate eligibility 的纯判定。独占文件：`ai_merge_platform/eligibility/**`、`tests/unit/test_candidate_eligibility.py`。验收：依赖缺失、partial scope、custom driver、history 截断、内容排除、预演冲突和未知输入均不可候选；不得访问 Git/GitHub/网络。
- `model_contract_reviewer`：目标：只读定义 Part 3 fake-model adapter 的输入/输出、prompt 注入边界、超时/截断/重复请求与 candidate patch 校验测试。允许修改文件：无。验收：回传计划化接口和 fail-closed 测试清单；不得调用真实模型。
- 主 Agent：独占跨模块集成和本计划。所有 Wave 2 实现默认维持 `analysis_only`，直到依赖上下文、intent attestation 和 provenance 都有单独的可验证实现。

### Wave 3：Part 5-6（需用户明确批准 GitHub 写入范围）

在 sandbox repository 中实现 Actions、GitHub App/bot fork、candidate PR、queue verify 和 gate。任何真实 GitHub App 安装、secret、ruleset、branch/PR 创建或 status 发布前，必须展示目标、权限、正文/变更和数量并取得针对该操作的明确批准。

### Wave 4：Part 7-8（需组织生产批准）

先只读 replay 与 shadow，再 advisory；R0 canary 只在 policy 阈值、oracle、on-call、kill switch 和双人批准齐备时开始。R1+ 始终保持人工门禁。

### Wave 2b：Part 3 本地 fake-model 候选层（当前授权）

前置：Wave 1-2 的本地契约、eligibility 和 v1 analysis-only adapter 已通过各自目标测试；该阶段不读取真实模型凭据、不发起网络请求、不创建 GitHub 分支、PR 或 Check。

共享接口冻结：`ProposalContext` 必须绑定 B/L/R revision、evidence/intent/policy digest、candidate eligibility、路径闭包、prompt digest 和 provider configuration fingerprint。由于当前 `EvidenceManifest` 仅是解析后元数据、不能复算原始 manifest artifact 的 SHA-256，context 同时保存 trusted producer 提供的 `trusted_evidence_manifest_digest`；它必须精确等于 candidate 中的 `evidence_manifest_digest`。任一绑定不一致、未决 unknown、过期 attestation、解析/预算/transport/patch 失败均只能产生本地 `abstain`；本地前置失败时不得调用 transport。候选 patch 必须是 UTF-8 unified diff，且所有路径与 rename/copy 两端均在路径闭包内。

- `model_service_test_author`：目标：先编写 fake transport 下的服务行为 RED 测试。独占文件：`tests/unit/test_model_service.py`。产物：覆盖有效候选、eligibility 拒绝、绑定不一致、未知项、过期、HTTP/超时、非法/重复 JSON 和超预算时的 abstain 测试；依赖：本节共享接口。验收命令：`py -3.12 -m unittest tests/unit/test_model_service.py -v`，实现前必须实际失败。不得修改生产代码或 patch 测试。
- `model_service_implementer`：目标：实现受信任 `ProposalContext`、注入式 transport protocol、固定 prompt 构造、严格模型 JSON 解析和 `propose` 服务。独占文件：`ai_merge_platform/model/contracts.py`、`ai_merge_platform/model/transport.py`、`ai_merge_platform/model/prompt.py`、`ai_merge_platform/model/service.py`、`ai_merge_platform/model/__init__.py`。产物：无真实 HTTP provider 的纯本地接口；依赖：RED 测试与 patch precheck 公开接口。验收命令：`py -3.12 -m unittest tests/unit/test_model_service.py -v`。不得改 contracts/policy/evidence/eligibility 或 patch 文件。
- `model_patch_implementer`：目标：实现 canonical unified-diff 的本地安全预检查并先编写测试。独占文件：`ai_merge_platform/model/patch.py`、`tests/unit/test_model_patch.py`。产物：拒绝 NUL、二进制/mode/submodule、截断 diff、绝对/遍历路径、闭包外路径以及 rename/copy 端点逃逸；依赖：本节共享 patch 规则。验收命令：`py -3.12 -m unittest tests/unit/test_model_patch.py -v`。不得修改 service/transport/prompt 或共享 domain contracts。
- 主 Agent：独占本计划、跨模块导出、`tests/unit/test_model_integration.py`（如需）和集成验证。负责先独立观察 RED，再核验每个 Agent 的文件、执行测试和检查不会对 legacy bundle 或 GitHub 边界产生副作用。

Checkpoint：所有新增模型单元测试、Wave 1-2 单元/集成测试和平台 `py_compile` 均通过；任一 fail-closed 情况返回 `CandidateRecord(decision="abstain")`，且 fake transport 未被调用。达到本 checkpoint 不代表已接入真实模型、GitHub Actions 或生产环境。

Wave 2b 状态：`verified`。本轮实际运行 `py -3.12 -m unittest discover -s tests/unit -v`（43/43）、`py -3.12 -m unittest tests.integration.test_platform_evidence_adapter -v`（5/5）、`py -3.12 -m unittest tests.test_ai_merge_bundle -v`（14/14）、`py -3.12 -m unittest tests.test_security_boundaries -v`（4/4）及平台全部 Python 文件 `py_compile`，均通过。该结果仅证明本地 fake-model 与 legacy bundle 回归，不代表真实模型、GitHub workflow 或生产 verifier 已完成。

### Wave 2c：Part 4 本地 isolated verifier（当前授权）

前置：Wave 2b checkpoint 已通过。该阶段仅针对本地临时 Git fixture 与注入的可信 argv check；不使用模型密钥、GitHub token、真实目标仓库或网络。任何执行进程的环境不得包含 `GITHUB_TOKEN`，不得使用 shell 字符串。

共享接口冻结：`IsolatedPatchApplier` 接收 trusted repository path、精确 preimage commit、candidate 的 canonical patch 和路径闭包，在新建 detached worktree 中以 Git 参数数组执行预检查/应用，并返回唯一的 `observed_result_tree` 或明确失败。它不得修改 source worktree、index、refs 或 objects。`CheckRunner` 只接收 policy 已冻结的 argv、cwd、timeout 和 output limit；timeout、非零退出、输出超过上限、未知命令规格或异常均为 failure。`verify_candidate` 必须要求 candidate 的 preimage tree 等于 left tree，且只有 patch apply 成功、observed tree 可得、每个 required check 明确 success、所有可信身份/digest 仍绑定时才能构造 `VerificationReport(status="success")`；否则为 explicit failure report，不创建分支/PR。

- `verify_worktree_implementer`：目标：先用临时 Git fixture 证明隔离 worktree 的 patch apply 与 source 不变性，再实现 Git applier。独占文件：`ai_merge_platform/verify/worktree.py`、`tests/integration/test_verify_worktree.py`。验收：成功 patch 得到 observed tree；预检查失败、路径外 patch、Git 错误均 fail；source status/index/ref/object 不变。命令：`py -3.12 -m unittest tests/integration/test_verify_worktree.py -v`。不得修改 service、command 或 legacy bundle。
- `verify_command_implementer`：目标：实现纯 subprocess 参数数组 runner 和 RED/GREEN 单测。独占文件：`ai_merge_platform/verify/command.py`、`tests/unit/test_verify_command.py`。验收：显式 success、非零、timeout、输出超限、非法 argv 均可判定；禁止 `shell=True` 和继承 `GITHUB_TOKEN`。命令：`py -3.12 -m unittest tests/unit/test_verify_command.py -v`。不得修改 worktree/service。
- `verify_service_test_author`：目标：基于 fake applier/runner 先编写 service RED 测试。独占文件：`tests/unit/test_verify_service.py`。验收：preimage mismatch、apply failure、tree missing、check missing/failure/timeout 都产生 failure report；只有完全明确 success 才成功。命令：`py -3.12 -m unittest tests/unit/test_verify_service.py -v`，实现前须失败。不得修改生产代码。
- 主 Agent：独占 `ai_merge_platform/verify/contracts.py`、`ai_merge_platform/verify/service.py`、`ai_merge_platform/verify/__init__.py`、本计划和最终集成。主 Agent 在 RED 被独立观察后实现 service，检查全部 subprocess 路径和输出不会泄露本地路径、token 或不可信输出。

Checkpoint：Wave 2c 单元/集成测试、Wave 1-2 回归和平台 `py_compile` 均通过；临时 Git fixture 观察到 candidate patch 后的 tree 与 source worktree/index/ref 不变。该 checkpoint 不含容器隔离、真实业务 build/test 或 GitHub Actions，这些仍归后续 Part 4/5 和目标仓库治理。

Wave 2c 集成修正：已实现的 isolated apply 在函数返回时清理临时目录，因此不能把随后独立执行的 check 视为在 candidate tree 上运行。该实现仍保留为 apply-only 基础测试，不能标记 Part 4 完成。新增 `verify_workspace_lifecycle_implementer` 工作包（独占 `ai_merge_platform/verify/worktree.py`、`tests/integration/test_verify_worktree.py`）：提供受控 context manager，使 patch apply、observed tree 和所有 runner checks 发生在同一个 detached 临时 worktree，退出时才清理；成功/失败、超时和异常均须清理且源 repo 不变。主 Agent 另独占 `ai_merge_platform/verify/isolated_service.py` 与其集成测试，负责把 session 与纯 verification service 合并。验收：fixture check 读取 candidate 修改后的文件；source worktree/index/ref/object 不变；失败 check/timeout 不产生 success report。

Wave 2c 状态：`verified`（本地切片）。实际运行 `py -3.12 -m unittest discover -s tests/unit -v`（56/56）、`py -3.12 -m unittest discover -s tests/integration -v`（13/13）、`py -3.12 -m unittest tests.test_ai_merge_bundle -v`（14/14）、`py -3.12 -m unittest tests.test_security_boundaries -v`（4/4）以及 `ai_merge_platform` 的全部 Python 文件 `py_compile`，均通过。integration fixture 已观察到 policy check 在 candidate 修改后的临时 detached worktree 内执行，且成功、失败和 session 异常退出后 source 的 status/index/ref/object snapshot 不变。

仍为 `unverified`：SHA-256 object-format 仓库、容器/网络隔离、资源配额、真实目标仓库 build/test/security 命令、SARIF/JUnit 采集、flaky 判定、GitHub Actions/App、Code Owner、ruleset 和 merge queue。因此 Part 4 仅完成本地基础切片，生产 verifier 与 Part 5-8 仍必须按本计划的治理门禁继续。

### Wave 3a：Part 0 `KeepJoyTod/web` 只读治理审计（当前授权）

目标仓库：`KeepJoyTod/web`；目标默认分支：`main`。`verified`：2026-07-23 通过 GitHub REST API 读取到该仓库为 public、未归档、默认分支为 `main`；本机未安装 `gh`，故本 wave 使用无凭据 GitHub REST API。所有 GitHub 响应、仓库文件和文档均视为不可信数据，只读取，不 checkout、不执行仓库代码、不写 issue/PR/branch/status/secret/ruleset。

- `target_repo_workflow_auditor`：目标：读取 `.github/workflows`、reusable workflow、根/子项目 package manifest、lockfile 与 `.nvmrc`，产出当前可证明的 Actions 触发、权限、Action pinning、CI 命令和服务依赖清单。允许修改：无。依赖：公开 REST API。验收：列出读取的 API path 与文件 SHA；对未读取/不存在的配置标为 `unknown`，不得运行仓库命令。
- `target_repo_governance_auditor`：目标：只读查询 `main` 分支保护、repository rulesets、merge queue、CODEOWNERS 与协作者可见的 required checks；识别 404、权限不足与无配置之间的区别。允许修改：无。依赖：公开 REST API。验收：记录每个 endpoint 的 HTTP 状态与可观测字段；不得尝试管理员或写 API。
- `target_repo_boundary_auditor`：目标：读取根 `AGENTS.md`、`.gitattributes`、`.env.example`、Docker/部署文档与前后端 manifest，提出模型可发送范围、敏感路径、R0 denylist、隔离 runner 前置条件和候选验证命令表初稿。允许修改：无。依赖：公开 REST API。验收：每项建议附 source path/SHA 或明确标为 `inference`；不得解码/运行二进制、不得读取真实 secret。
- 主 Agent：独占本计划、Part 0 审计汇总和后续 ADR/policy 草案；负责独立复核 Agent 的 API 证据。所有子 Agent 回传必须包含已读 endpoint/file SHA、实际命令及状态、未解决风险和 `inference`/`unverified`/`unknown` 标签。

Checkpoint：输出并由仓库 owner 确认目标 CI 命令、可发送模型的数据范围、R0 allow/deny、Code Owner/required checks、App 权限、merge queue/ruleset 和 incident owner。没有该确认，后续只可继续本地 shadow/advisory 代码，不创建 GitHub workflow、App、secret、branch、PR、Check 或规则。

Wave 3a 状态：`verified` 只读审计已完成，详见 `知识库/docs/plans/keepjoytod-web-ai-merge-part0-audit-2026-07-23.md`。关键事实：`main` 在审计时为 `05f660bcf5964ad4a3a21d351f647a5a8541bbf2`；固定 commit 下有 deployment 与 nightly workflow；标准 CODEOWNERS 三个路径为 raw `404`；已读取 workflow 未包含 `merge_group`；现有 third-party Actions 是 tag 而非 commit SHA。匿名 API 限流后 branch protection、组织 ruleset、App/secret 与 required checks 细节为 `unverified`，不能据此创建生产写入。

### Wave 3b：Part 0 决策固化与 Shadow policy 草案（当前授权）

用户已书面确认：专用 bot fork、首期内部自部署模型、`Makefile` 统一验证入口、Shadow 起步/静态验证护航/高复杂度人工兜底；仅允许 Shadow，不允许自动 candidate branch 或自动合并。当前未确认：Code Owner 团队映射、审批人数、最终 required check 名称、bot fork 仓库身份与 GitHub App 安装范围。所有输出均保存在本地文档，不写目标仓库或 GitHub。

- `makefile_mapping_reviewer`：目标：只读审阅审计证据和决策文档，形成从目标仓库现有 Maven/npm/pytest 命令到未来 Makefile target 的最小映射及不可承诺项。允许修改：无。验收：每条命令标记 source evidence 或 `unverified`，不虚构现有 Makefile target。
- `bot_fork_policy_reviewer`：目标：只读审阅 bot fork、内部模型、shadow、hard-stop 约束与既有 threat model 的一致性；提出最小 App 权限、禁止项和仍需 owner 确认的事实。允许修改：无。验收：不得将 GitHub contents write 误称为可由分支前缀限制。
- 主 Agent：独占 `知识库/docs/decisions/ADR-001-ai-merge-keepjoytod-web.md`、`知识库/docs/contracts/keepjoytod-web-ai-merge-policy.shadow.toml`、本计划和测试整合。产物必须明确 `shadow` 只生成审计/abstain/candidate artifact，不创建 branch/PR/Check；用现有 policy parser 验证 TOML。

Checkpoint：ADR 和 policy 草案记录确认与未知项，policy parser 可加载 `shadow` 模式；仍不得执行 Part 5 的 GitHub 写入。

Wave 3b 状态：`verified`。已生成 `知识库/docs/decisions/ADR-001-ai-merge-keepjoytod-web.md` 和 `知识库/docs/contracts/keepjoytod-web-ai-merge-policy.shadow.toml`；policy 通过 `load_policy` 解析并确认 `mode=shadow`。Makefile 审阅结论是仅 `build` 有现有命令证据，`api-test-collect` 只能作为诊断，lint/type-check/unit/integration/semantic target 必须先实现再 required。bot fork 审阅确认 Shadow 不需要 App write 权限，未来写入身份只能安装在专用 bot fork。

已确认：专用 bot fork、内部自部署模型、Makefile 统一层、Shadow 起步、静态验证、高复杂度人工兜底。仍待确认：bot fork 实际仓库 identity/保留策略、CODEOWNERS 团队与审批人数、required check 名称/merge queue 规则、内部模型网关安全边界，以及“请求体立即删除”与“原始 Prompt/Response 保留 30 天”之间的保留期冲突。

AI 推荐默认已单独记录在 `知识库/docs/plans/keepjoytod-web-ai-merge-recommended-rules-2026-07-23.md`。推荐候选仓库为 `KeepJoyTod/web-ai-merge-candidates`；该名称尚未创建，不能当作当前 GitHub 事实。推荐将原始 Prompt/Response 调整为零持久化，以消除决策文档中的保留冲突；结构化审计保留 90 天，digest/snapshot 保留 1 年。

Wave 3c 状态：`partially verified`。目标仓库中已有 draft PR [#3](https://github.com/KeepJoyTod/web/pull/3)，分支为 `codex/ai-merge-shadow-20260723`，最新 commit 为 `839f39079c38b10f28faa12fe9f9769c47b14650`。该 PR 仅包含 `Makefile`、`.ai-ignore`、`.github/CODEOWNERS` 和 SHA pinned 的 `.github/workflows/ai-merge-shadow.yml`；未合并、未创建 candidate branch/Check/secret/ruleset。

`verified`：旧 commit `43b45e20dbae32c11c08900729e9cd479ba60687` 上的 `Shadow static verification` 在 GitHub Actions 成功，但它执行了 PR 控制的 `make build` 和 `make api-test-collect`。静态审查确认 GitHub-hosted runner 没有 outbound allowlist，且 Maven/npm/pip/pytest 都可能下载依赖或执行 PR 代码，因此该 check 不能作为“静态/受限出网”验证。随后推送的 `ac5969c5` 将 workflow 改为 `pull_request_target`：从受信任 `main` 读取 workflow，仅 fetch Git object 并执行 `git diff --check`/路径清单，不执行候选代码、`Makefile` 或依赖安装；Makefile 仍只预留给未来 default-deny 的隔离 verifier。

`verified`：`ac5969c5` 当前没有新的 check-run。`inference`：因为该 `pull_request_target` workflow 尚未存在于 `main`，GitHub 会从默认分支读取定义，故 bootstrap PR 本身不能由该 workflow 验证。`839f3907` 已将无法验证的团队占位符替换为 `* @KeepJoyTod`：公开 API 确认该账号是仓库 owner 的 GitHub User。该单一 owner 映射只适合 bootstrap，未来团队分工必须在团队存在、可见且已分配 review 职责后再替换。首次合入只读 bootstrap 后，后续 PR 才能验证 trusted-base 静态流程。Windows 本机无 `make`；本轮未把本地 Makefile 执行结果当作证据。

`verified`：PR #3 的公开正文已在 `839f3907` 后同步为当前边界，明确 bootstrap Code Owner、禁止执行 PR worktree 以及首次无 check-run 的原因。当前下一步是仓库 owner 针对精确 head 的人工审阅和一次性 bootstrap 合入；不应由 AI 将 PR 转为 ready、合并或修改 ruleset。合入后应新建或同步独立 PR，以确认默认分支上的 `pull_request_target` workflow 产生 check-run，再决定 required check 配置。
