# KeepJoyTod/web AI Merge 落地执行计划

日期：2026-07-24
状态：`proposed`。本文件是实施任务清单；远端 GitHub 写入、GitHub App、bot fork、secret、Ruleset、Merge Queue 和内部集群配置均需仓库 owner/SRE 单独批准后才执行。

## 目标与边界

目标是在 `KeepJoyTod/web` 建成如下闭环：固定精确 `base / left / right`，产生 Git/Mergiraf/AI 的有限候选或 `abstain`，在无凭据隔离环境验证，经 Code Owner 审批与 `merge_group` 最终 SHA 重验后由人合入。

首期不包含自动合并。R1+ 与敏感路径永远人工；R0 在 Shadow 和历史回放达标前也仅建议模式。

## 当前基线

`verified`：本地已有 `ai_merge_bundle`、`evidence_v2` 的三方身份采集与投影、model fake transport/JSON/patch precheck、policy/eligibility，以及同一 detached worktree 生命周期内的 patch 验证。测试入口包括 `tests/unit`、`tests/integration`、bundle 和 security tests。

`unverified`：真实内部模型、可执行的完整 Makefile 验证矩阵、default-deny runner、GitHub App/bot fork、CODEOWNERS/Ruleset/Merge Queue 的实际生产配置。

## 依赖图

```text
P0 治理确认 ──> P1 证据制品 ──> P2 候选阶梯 ──> P3 模型 transport
      │                │                 │                  │
      └──> P4 Makefile/隔离 runner ──────┴────────────> P5 sandbox 编排
                                                               │
                                                         P6 GitHub 治理
                                                               │
                                                         P7 回放与试点
```

## Part 0：治理与外部前置条件

### Task 0.1：合入并验证只读 Shadow bootstrap

范围：仓库 owner 审阅并合入现有 draft Shadow PR；再创建一个无害后续 PR，确认 default-branch 定义的 `pull_request_target` 静态 check 实际运行。

依赖：无。

验收：check 不 checkout 或执行 PR worktree；只做可信基线 Git 静态检查；新 check-run 绑定后续 PR 的精确 SHA。

负责人：仓库 owner。推荐模型：`Luna` 用于只读状态核对。

### Task 0.2：冻结生产治理输入

范围：由 owner/SRE 确认真实 Code Owner、审批人数、Ruleset、required checks、Merge Queue、管理员 bypass、bot fork 名称/可见性、模型数据边界和 on-call。

依赖：Task 0.1。

验收：写入 ADR/政策配置；未知项保持 `unknown`；未确认前系统只能 Shadow/`abstain`。

负责人：仓库 owner、SRE、安全 owner。推荐模型：`Sol` 用于约束审查。

## Part 1：完善可审计 Evidence v2

### Task 1.1：导出受控证据制品

范围：在现有 `evidence_v2` collector 之上实现 committed-object 的受控导出：B/L/R manifest、path closure、脱敏 UTF-8 diff/snapshot、`.gitattributes`、Git 版本、artifact SHA-256。

文件范围：`ai_merge_platform/evidence_v2/`、`tests/integration/test_evidence_v2_*.py`。

依赖：Task 0.2 的数据分类与 denylist。

验收：二进制、LFS、submodule、超限文件、敏感路径、custom merge driver、partial scope、多个最佳 merge base 都 fail-closed；源仓库和工作区不变。

规模：M。推荐模型：`Sol`。

执行状态（2026-07-24）：`verified locally`。已新增 `ai_merge_platform/evidence_v2/artifact.py`，从固定 committed B/L/R 导出完整 changed-path closure、UTF-8 patch/snapshot 和相关 `.gitattributes`，并用 canonical manifest、逐制品 size/SHA-256 与整体 `artifact_digest` 绑定。partial scope、敏感或 denylisted 路径、secret、binary、非 UTF-8、LFS、submodule、symlink、自定义 merge driver、单文件/总 blob/总 artifact 超限均 fail-closed；导出前后重新解析原始 ref。定向 artifact 集成测试 `6/6`、仓库全量 `unittest` `102/102` 和 `py_compile` 已通过。该状态只完成 Task 1.1 的本地受控导出，不代表 Task 1.2 intent/provenance 绑定、GitHub Actions 或生产 candidate 已完成。

### Task 1.2：意图与 provenance 绑定

范围：定义 owner intent/attestation schema，将 evidence、policy、B/L/R、producer、过期时间和 artifact digest 绑定到 `ProposalContext`。

文件范围：`ai_merge_platform/evidence_v2/`、`ai_merge_platform/model/contracts.py`、对应 unit/integration tests。

依赖：Task 1.1。

验收：任何 digest/B-L-R/policy/attestation mismatch 或过期均不调用 model transport，直接生成 `abstain`。

规模：M。推荐模型：`Sol`。

执行状态（2026-07-24）：`verified locally`。`IntentAttestation` 已升为不兼容旧 v1 的 v2 schema，直接绑定 repository identity、artifact digest、producer/run、B/L/R、policy、intent、approval source、左右 owner 身份与签署时间、issued/expires。`ProposalContext` 在构建 prompt 和调用 transport 前重算真实 EvidenceManifest 与 Task 1.1 artifact manifest digest，并校验完整 path closure、Git object format/version、artifact integrity、可信 producer/run、owner attestation 和 unresolved unknowns；任一 mismatch、类型污染或过期均确定性 `abstain` 且 transport 零调用。Task 1.2 定向 binding `2/2`、最终全仓库 `unittest` `113/113` 与 `py_compile` 已通过。该状态不包含 GitHub CODEOWNERS 事件签发、OIDC producer 证明、外部 artifact store 或真实模型 transport。

### Checkpoint A

- [x] 全部 evidence/model 单元与集成测试通过（本地 fake transport）。
- [x] 可从固定三方输入生成无敏感源码泄露的 evidence artifact。
- [x] 任一未决未知项都不能产生 candidate。

## Part 2：确定性候选阶梯

### Task 2.1：Git `merge-tree` 适配器

范围：在隔离对象库/临时 worktree 调用 `git merge-tree --write-tree`，记录 result tree、冲突类别、Git 版本、策略选项和退出语义。

文件范围：新增 `ai_merge_platform/candidates/git_baseline.py`、`tests/integration/test_git_baseline.py`。

依赖：Checkpoint A。

验收：不修改 source repo；所有结果绑定 B/L/R；clean 仅为候选来源，不是成功 gate。

规模：M。推荐模型：`Terra`。

执行状态（2026-07-24）：`verified locally`。已新增 `ai_merge_platform/candidates/git_baseline.py`，基于 Evidence v2 collector 固定唯一最佳 B/L/R，并在临时 bare object database 中以 source objects 只读 alternate、isolated `GIT_OBJECT_DIRECTORY` 和空 repository config 执行 `merge-tree --write-tree --messages -z --merge-base <B>`；审计结果显式记录 strategy=`ort`、授权 strategy options 和 configuration mode。result tree 在临时对象库内同时通过 `cat-file -t` tree 类型与非 connectivity-only `fsck` 的可达对象存在性、内容及哈希验证；退出码、status、tree 和 NUL 协议必须一致。解析只使用 Git 文档定义的 NUL record 与 stable conflict type，不解析自由文本，并保留逐条 type↔paths conflict record；未知 conflict type、非 portable path、`ours/theirs` 等未授权语义策略、缺失或损坏的未改动 blob 均 fail-closed。已覆盖 clean informational record、content、modify/delete、rename/delete、截断协议、exit/status mismatch、ref drift、多最佳 base、危险/语义策略参数、重复确定性和 source objects 不变。定向测试 `16/16`、全仓库 `unittest` `131/131` 与相关模块 `py_compile` 已通过。clean 结果仍只是 deterministic candidate source，不代表构建、测试、安全、契约验证或生产合并成功。

### Task 2.2：可选 Mergiraf adapter

范围：仅在法务批准 GPL-3.0 后，为支持的文本路径调用固定镜像/二进制摘要的 Mergiraf；输出统一 patch/tree 或回退 `abstain`。

文件范围：新增 `ai_merge_platform/candidates/mergiraf.py`、`ai_merge_platform/policy/`、对应 tests 和镜像说明。

依赖：Task 2.1、法务确认。

验收：顺序敏感、rename/delete、配置/lockfile/SQL、路径闭包外和工具异常全部回退；Mergiraf 输出仍必须经过 Part 4 验证。

规模：M。推荐模型：`Sol`。

### Task 2.3：统一 candidate 选择器

范围：按 `git -> mergiraf (eligible) -> model -> abstain` 的固定顺序创建 `CandidateRecord`，并记录 source、输入/输出 tree、版本 digest 和风险原因。

文件范围：新增 `ai_merge_platform/candidates/service.py`、`ai_merge_platform/candidates/contracts.py`、unit tests。

依赖：Tasks 2.1-2.2。

验收：同一输入重复执行结果可审计；未知或高风险路径不降级风险、不跳过 `abstain`。

规模：M。推荐模型：`Terra`。

执行状态（2026-07-25）：`verified locally`。已新增 `ai_merge_platform/candidates/contracts.py` 与 `service.py`。选择器复用全局唯一的 patch `CandidateRecord`，以 `CandidateSelection` 记录 source、input/claimed-result tree、source version digest、风险码和逐尝试 trace。Git clean 结果在隔离对象库销毁前导出受控 `left.tree -> result_tree` UTF-8 patch，并再次通过现有 path closure precheck 后才能成为 candidate；空/超范围/不支持 patch 和 Git 基线异常均直接 `abstain`，不调用模型。冲突时固定记录 Git rejected、Mergiraf `mergiraf_disabled_legal`，只有注入 transport 且既有 Evidence v2 context 完整可信时才调用既有 `model.propose`；模型 abstain、异常或绑定/patch 不一致均保留 trace 并 fail-closed。定向 selector `6/6`、Git baseline `16/16`、全仓库 `unittest` `137/137` 与相关模块 `py_compile` 已通过。未实现 Mergiraf 二进制、真实模型网关、验证 runner 或外部写入。

## Part 3：真实内部模型 transport

### Task 3.1：冻结模型网关配置契约

范围：定义 endpoint allowlist、mTLS/service identity、OpenAI-compatible request schema、模型版本、超时/大小预算和零持久化审计字段；不将 secret 写入仓库。

文件范围：`知识库/docs/contracts/`、`ai_merge_platform/model/contracts.py`、config validation tests。

依赖：Task 1.2 与内部模型网关 owner。

验收：endpoint、TLS、认证、预算或配置 fingerprint 异常全部 fail-closed；配置文件不含 token。

规模：S。推荐模型：`Sol`。

执行状态（2026-07-25）：`verified locally`。已新增
`ai_merge_platform.model.ModelGatewayConfig`、`GatewayRetention`、
`load_model_gateway_config` 和版本化配置契约文档。加载器只接受单一
`[model_gateway]` TOML 段和受信控制面独立注入的 SHA-256
fingerprint；严格拒绝未知字段（包括 token/API key/authorization）、非
HTTPS 或非 allowlisted endpoint、非 mTLS、非 SPIFFE service identity、
内联密钥材料、浮动模型版本、越界 timeout/size、非 zero retention 及
原文审计字段。仓库中没有真实 endpoint、证书、私钥或 token。实际运行
`py -3.12 -m unittest tests.unit.test_model_gateway_config tests.unit.test_model_service -v`
（13/13）以及逐文件单元回归（合计 70/70）均通过；两次 aggregate
`unittest discover` 因 64/124 秒超时未得到可判定结果，未计为通过。真实
网关、外部证书解析、HTTP/mTLS adapter、网络策略及生产控制面仍未实现。

### Task 3.2：实现生产 ModelTransport adapter

范围：实现注入式 HTTP/mTLS transport；只接受 `ProposalContext` 的受控 prompt，返回严格 JSON，故障统一映射到 `abstain`。

文件范围：`ai_merge_platform/model/transport.py`、新 adapter module、`tests/unit/test_model_transport.py`。

依赖：Task 3.1。

验收：429/5xx/timeout/重定向/TLS/重复 JSON/截断/prompt injection 的测试均不可产生 candidate；不得执行 shell、Git 或候选代码。

规模：M。推荐模型：`Sol`。

执行状态（2026-07-25）：`verified locally`。已新增
`ai_merge_platform/model/openai_transport.py`：
`OpenAIChatCompletionsTransport` 复用既有 `ModelTransport` 调用口，只有
config 与受信 fingerprint 匹配后才向显式注入的 `MtlsHttpClient` 发送固定
OpenAI Chat Completions 请求。请求没有 Authorization/token 或调用者自定义
headers；response 必须保持同一 endpoint、TLS 已验证、2xx、identity 编码、
有界 UTF-8 且只有一个 assistant content。429/5xx/timeout/重定向/TLS/预算/
重复或非法 JSON envelope 均抛出本地错误，既有 `propose` 会将其转为
`transport_failure` abstain。定向 `unittest`（transport、model service、
Evidence v2 binding）15/15 通过。该状态只证明 fake mTLS client 下的 adapter
边界；真实 HTTP/mTLS client、证书解析、内部模型、版本回执、零保留证明和
网络策略仍未实现或验证。

### Checkpoint B

- [ ] fake transport 与真实 adapter 均通过相同契约测试。
- [ ] 模型只输出 patch 或 `abstain`，无写 GitHub、无凭据泄露。
- [ ] prompt/response 默认不落盘，只有结构化 digest/audit event。

## Part 4：真实 Makefile 与隔离验证环境

### Task 4.1：建立真实 Makefile 验证矩阵

范围：在目标仓库实现并验证 `build`、`lint`、`type-check`、`unit-test`、`integration-test`、`semantic-check`；每个 target 声明路径范围、服务依赖、timeout 和机器可读结果。

文件范围：`KeepJoyTod/web` 的 `Makefile`、必要的测试/CI 配置。此任务需要目标仓库写入批准。

依赖：Task 0.2、CI owner。

验收：每个 target 有真实成功和失败证据；`pytest --collect-only` 仅保留诊断，不可冒充 integration test。

规模：L，按 target 拆成 S/M 子任务。推荐模型：`Terra`。

执行状态（2026-07-25）：`partially verified locally`。已在
`知识库/archives/target/KeepJoyTod-web` 新增根目录 `Makefile`，将已存在的 Bash 语法、
Compose 双 profile、部署 dry-run、后端编译和两个前端 build 收敛为
`verify-static`；`api-test-collect` 单独保留为仅导入/语法收集。现有
`deployment-check.yml` 与 `nightly-test.yml` 的活跃 Linux/macOS 检查均改为
调用 Makefile；PR 路径范围已覆盖 `frontend/**`、`frontend-admin/**` 与
`api_testcases/**`，并新增独立的 API collection job。真实执行证据：Bash syntax、Compose config、两个 dry-run、
后端 Maven compile、两个前端 `npm ci + build` 和 API `pytest --collect-only`
均成功；API 收集到 53 项，未运行会写入数据的用例。仓库尚无可验证的
lint、unit、隔离 integration 或 semantic 命令，相关 target 明确
fail-closed，不能作为通过结果。当前本机没有 GNU Make，故尚未在本机解析
并执行 Makefile；GitHub Actions 运行以及仓库 owner 配置为 required check
仍为 `unverified`。Task 4.1 只有在补齐这些真实 gate、隔离 fixture 与 CI
成功证据后才可标记完成。

### Task 4.2：部署 default-deny 验证 runner

范围：构建短生命周期 self-hosted runner/Kubernetes Job，固定镜像 digest/SBOM，默认拒绝公网、无生产凭据，只允许内部依赖镜像。

文件范围：基础设施仓库/runner manifests，或新增 `infra/ai-merge-runner/`；不得与业务代码混写。

依赖：Task 4.1、SRE 批准。

验收：candidate 在 detached worktree session 内执行 Makefile；无 `GITHUB_TOKEN`、模型 token；超时、超输出、非零、网络越权均显式失败且自动清理。

规模：L，拆为 runner image、network policy、command adapter、integration fixture。推荐模型：`Sol`。

执行状态（2026-07-25）：`partially verified locally`。已在目标仓库新增
`infra/ai-merge-runner/`：专用 restricted namespace、禁用 SA token 自动挂载、
全 ingress/egress default-deny、ResourceQuota/LimitRange，以及有意不可执行的
空容器 suspended Job activation gate；目录没有 Secret、RBAC、镜像、环境注入、
host mount 或 privileged 字段。控制面新增纯 `ai_merge_platform.runner`
profile/command-policy 契约，固定 image digest、command ID、资源/PID/timeout/
输出预算与安全上下文，任何 shell、原始 argv、可变镜像、网络非 default-deny、
token/Secret/环境注入或未知字段都 fail-closed。现有 verifier 也已收紧宿主
环境继承，排除 HOME、代理、SSH、云/OIDC/Actions/GitHub 凭据和 GIT 覆盖。
本地定向单元/集成测试 23/23 与模块 `py_compile` 通过。尚无真实 Kubernetes
cluster/CNI enforcement、SRE approved image digest/SBOM、admission policy、离线
依赖 preparation、cgroup 子孙进程清理或 runner identity；因此未部署、未执行
候选代码，Task 4.2 不能标记完成。

### Task 4.3：发布 `ai-merge-verify` 聚合报告

范围：将 observed result tree、每项 Makefile check、工具版本、SARIF/JUnit 摘要和 failure reason 汇总为不可变验证报告。

文件范围：`ai_merge_platform/verify/`、`tests/integration/test_verify_*.py`。

依赖：Tasks 2.3、4.1-4.2。

验收：tree/SHA/digest 不匹配、缺失/跳过 check、flaky/timeout 或高危安全结果均不能为 `success`。

规模：M。推荐模型：`Sol`。

执行状态（2026-07-25）：`partially verified locally`。已新增纯
`ai_merge_platform.verify.report` 聚合器：canonical report digest 绑定 candidate
的 B/L/R、candidate/evidence/intent/policy/patch digest、claimed/observed tree、
runner profile、producer、工具版本、逐项 check receipt 与 JUnit/SARIF 受限摘要。
candidate left tree 必须与 verification context 相同；evidence artifact digest
必须与 candidate evidence manifest digest 相同；缺失/重复/跳过 check、tree
mismatch、JUnit 非全绿及 SARIF high/critical 均不能产生 success。隔离 verifier
在 checks 后将 disposable worktree 的全部变化写入 index 并重新计算 tree；任何
变化均产生 `POST_CHECK_TREE_MISMATCH` failure。本地 31/31 定向单元/集成测试
通过。尚未实现可信 runner receipt、报告签名、write-once 存储、真实 SARIF/JUnit
严格解析或 GitHub 发布/gate，因此不能标记为生产完成。

## Part 5：Sandbox GitHub 编排

### Task 5.1：Sandbox Shadow 工作流

范围：在独立 sandbox repo 连接 `pull_request` 到 evidence、candidate/abstain 和 verification artifact；fork PR 无模型 secret、无 write token。

文件范围：sandbox `.github/workflows/`、`ai_merge_platform/github/`（新增）、workflow tests。

依赖：Checkpoint B、Task 4.3、sandbox repo 和只读身份批准。

验收：stale event、artifact 篡改、B/L/R mismatch、未知 producer 均不创建候选；不执行 PR worktree 的非静态代码。

规模：L，拆为 event parser、artifact handoff、workflow fixture。推荐模型：`Terra`。

执行状态（2026-07-25）：`partially verified locally`。已新增纯
`ai_merge_platform.github.shadow`：仅将 GitHub pull request payload 投影为有界
数据，校验 action、目标仓库/分支、PR head/base SHA 与 candidate left/right commit
精确一致；再重算 Evidence v2 manifest/artifact digest，并复验 candidate、
proposal context、verification report、B/L/R、intent、policy、patch/tree 与 trusted
verifier 的绑定。任一畸形、stale、篡改、非 success 或未知 producer 都只返回
`abstain`；该层不含网络、GitHub API、子进程、token/secret 输入或外部写入。fork
PR 可以被投影，但本层没有模型 secret 或 write token。已新增本地 handoff 契约和
7 项行为测试；与候选、模型和隔离 verifier 的扩展定向回归共 50/50 通过。尚未提供
只读 GitHub App/OIDC 身份或 artifact store；本地 handoff 本身不能证明 fork
隔离、required check 或 evidence/candidate/report 的真实 GitHub 集成。

Sandbox 静态增量（2026-07-25）：`verified`。已创建私有仓库
`KeepJoyTod/web-ai-merge-sandbox`，默认分支为 `main`。`main` 的
`27902f91fbbcb5441317066020cb42f2aa6ff75f` 加入了受信默认分支定义的
`pull_request_target` workflow，权限为 `contents: read` 与
`pull-requests: read`；它只 checkout trusted base、fetch 并复验精确 PR head
object、执行 `git diff --no-ext-diff --check` 和路径清单，不执行 PR worktree、
`Makefile`、依赖或模型。文档-only PR #1 的 head 为
`a16209199ca8256cbb47944366524ac72637b447`，关联的
`AI Merge Shadow Static / Shadow static evidence validation
(pull_request_target)` check 已在 5 秒内成功。该观察证明 Sandbox 的
trusted-base 事件与静态 Git 路径可运行；它不证明 evidence/candidate/report
artifact handoff、fork 隔离、GitHub App/OIDC、artifact store、required check 或
任何自动写入已可用。

### Task 5.2：Candidate bot fork 写入器

范围：只有 maintainer 显式触发且 verify success 时，向专用 bot fork 写 candidate branch/draft PR；上游保持 contents read。

文件范围：`ai_merge_platform/github/candidate_writer.py`、sandbox workflows/tests。

依赖：Task 5.1、bot fork 与 GitHub App 精确权限批准。

验收：未授权 dispatch、失败验证、`abstain`、stale SHA 或高风险路径都不写 ref；candidate 的 parent/diff/manifest 精确绑定验证报告。

规模：M。推荐模型：`Sol`。

执行状态（2026-07-25）：`partially verified locally`。已新增纯
`ai_merge_platform.github.candidate_writer` 的 `CandidateWriteRequest`、
`CandidateWritePlan` 与 `plan_candidate_write`。它只在显式
`workflow_dispatch`、格式受限的 dispatch ID/UTC timestamp、受信控制面注入的 maintainer
标志、ready Shadow handoff、完整 candidate
和 success VerificationReport 的 B/L/R、tree、patch/evidence/intent/policy digest
均绑定时输出最小化 `ready` plan；分支和 draft PR 标题由 candidate digest 确定性
派生。任一 trigger、身份、目标、分支、handoff、报告或 revision 不一致均为
`abstain`。该模块没有 GitHub API、网络、Git、子进程、文件、环境变量、token 或
secret 输入，也不含 patch/源码/原始 payload 输出。当前只记录 dispatch identity 与时间，
不自行证明 allowlist、时效或未重放；这些必须由未来受信发布器持久化和复验。新增 5 项
RED→GREEN 单元测试；
与 Shadow、candidate selector、report 的定向回归共 25/25 通过。真实 bot fork、
GitHub App/OIDC、artifact store、远端 parent/diff/result-tree 重验、draft PR 创建和
重放防护存储仍未实现或验证，不能产生真实写入。

### Checkpoint C

- [ ] Sandbox 可完成一次低风险冲突的 evidence -> candidate/abstain -> verify 流程。
- [ ] 无上游写入、无模型/生产 secret、无默认网络。
- [ ] source repo 与 candidate/verification tree 均可重算和审计。

## Part 6：GitHub 治理与最终 SHA gate

### Task 6.1：配置 CODEOWNERS、Ruleset 与 required checks

范围：在上游仓库写入真实 owner 映射、required checks、bypass policy；不将 placeholder team 当作生产事实。

依赖：Task 0.2、Checkpoint C、仓库管理员批准。

验收：R1+ 与敏感路径必须 owner 审批；AI identity 不可审批；`skipped`/`neutral`/未知发布者不满足 gate。

规模：M。推荐模型：`Terra`。

### Task 6.2：实现 `merge_group` 最终 SHA 重验

范围：监听 `merge_group`，对队列实际 SHA 重采集三方身份、重新验证并仅由可信发布者写 `ai-merge-queue-verify`/`ai-merge-gate`。

文件范围：上游 workflows、`ai_merge_platform/github/gate.py`、sandbox/target tests。

依赖：Task 6.1、Task 4.3。

验收：PR head 的历史成功不可复用；queue SHA 变化、缺 artifact、审批过期、bypass 或 mismatch 都显式失败。

规模：M。推荐模型：`Sol`。

## Part 7：回放、Shadow、Advisory 与受控试点

### Task 7.1：构建历史回放与人工 oracle

范围：从批准的历史合并生成脱敏 replay corpus，标注风险、可接受解、验证结果和后续回滚/hotfix 信号。

依赖：Checkpoint C、历史数据/合规批准。

验收：按仓库/时间切分，包含失败/超时/abstain 负样本；不将开发者历史 resolution 直接当行为真值。

规模：L，数据提取可分批。推荐模型：`Sol`，批处理可用 `Luna`。

### Task 7.2：Shadow 与 Advisory 指标门槛

范围：先 100% Shadow 对照，再让 maintainer 查看 draft candidate；报告 auto-accept precision、严重度加权错误接受率、coverage、abstain、验证失败和 7/30 天回归率。

依赖：Task 7.1、Part 6。

验收：任何 P0、审计断裂、身份错配或高风险错误接受立即 `disabled`；R0 自动接受需单独双人批准，R1+ 持续人工。

规模：M。推荐模型：`Sol`。

## 执行顺序与并行

1. 严格顺序：Part 0 -> Part 1 -> Part 2/3 -> Part 4 -> Part 5 -> Part 6 -> Part 7。
2. 可并行：Task 1.1 与 0.2 的文档确认；Task 2.1 与 3.1；Task 4.1 的各 Makefile target；Task 4.2 的 runner image/network policy。
3. 不可并行：candidate writer 与上游 Ruleset；`merge_group` gate 与真实 required check 名称；任何外部写入与其审批。

## 用户侧待办

1. 合入 Shadow bootstrap PR，并用后续 PR 验证 check-run。
2. 给出真实 Code Owner/审批、Merge Queue、Ruleset/bypass 规则。
3. 确认 Mergiraf GPL-3.0 使用许可。
4. 提供内部模型网关的非敏感契约：地址类型、mTLS/身份方式、零保留要求、模型版本策略。
5. 提供隔离 runner 所在环境、内部依赖镜像、真实测试命令和候选 bot fork 名称。

## Definition of Done

- 每次合并都可复现 B/L/R、candidate source、result tree、验证报告和最终 queue SHA。
- 任一未知、失败、超时、越权、证据不一致或缺少审批都 fail-closed。
- 只有可信 `merge_group` final-SHA 验证 + Code Owner 审批可允许人工合入。
- 上游默认分支从未向 AI/model/candidate writer 授予写入或审批权。
