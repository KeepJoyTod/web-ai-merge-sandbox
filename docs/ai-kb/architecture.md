# Architecture and boundaries

## Metadata 示例

### Metadata

- scope: `project`
- status: `unverified`
- tags: `architecture`, `project-knowledge`, `boundary`
- keywords: `模块边界`, `目录结构`, `术语`
- aliases: `组件边界`
- symptoms: `需要确认某职责归属或模块关系`
- modules: `src/example`
- task_type: `analysis`
- source_paths: `relative/path.md`
- evidence: 待在当前工作区读取并复核的结构证据。
- verification: `rg --files`; 读取相关源码、配置或测试。
- expires_when: 项目目录、模块边界或核心术语发生变化时。

## AI Merge 平台结构

### Metadata

- scope: `project`
- status: `verified`
- tags: `architecture`, `ai-merge`, `fail-closed`
- keywords: `base left right`, `evidence`, `candidate`, `verification`, `shadow`
- modules: `ai_merge_bundle`, `ai_merge_platform`, `tests`, `docs/contracts`
- task_type: `analysis`, `implementation`
- source_paths: `README.md`; `ai_merge_bundle`; `ai_merge_platform`; `tests`
- evidence: 2026-07-25 迁移后读取目标目录并核对 Python import 与测试结构。
- verification: `rg --files ai_merge_bundle ai_merge_platform tests docs`；运行 `docs/ai-kb/commands.md` 中的测试。
- expires_when: 包边界、候选阶梯、验证器或 GitHub handoff 契约变化时。

`ai_merge_bundle` 负责固定 B/L/R committed objects 和生成受控 artifact；`ai_merge_platform` 负责 eligibility、Git baseline、模型候选、隔离验证与 GitHub handoff。`ai_merge_platform` 直接依赖 `ai_merge_bundle`，反向不依赖团队知识库。

平台输出只分为 candidate/ready 或 abstain/failure。`ready` 不是授权，真实合并仍依赖受信 GitHub 控制面、Code Owner 和 merge queue final SHA 重验。

## GitHub 发布授权与 Final-SHA 边界

### Metadata

- scope: `project`
- status: `verified`
- tags: `github`, `publisher`, `replay`, `final-sha`, `fail-closed`
- keywords: `SqliteReplayStore`, `PublicationAuthorization`, `merge_group`, `CODEOWNERS`
- modules: `ai_merge_platform/github/publisher.py`, `ai_merge_platform/github/replay.py`, `ai_merge_platform/github/final_sha.py`, `.github/workflows/ai-merge-final-sha.yml`
- task_type: `implementation`, `security`
- source_paths: `ai_merge_platform/github/publisher.py`; `ai_merge_platform/github/replay.py`; `ai_merge_platform/github/final_sha.py`; `tests/unit/test_github_publisher.py`; `tests/unit/test_github_replay.py`; `tests/unit/test_github_final_sha.py`
- evidence: 2026-07-25 本轮实现纯 publisher authorization/receipt 边界、SQLite 原子 replay reservation、PR/merge-group 精确 SHA gate、只读 Final-SHA workflow 和 CODEOWNERS bootstrap；未调用真实 GitHub 写 API。
- verification: 定向 18/18、unit 127/127、bundle 18/18、integration 47/47；完整 `verify` 退出 0，耗时 335.2 秒。
- expires_when: publisher identity、replay backend、GitHub workflow、Ruleset、CODEOWNERS 或 merge queue 契约变化时。

publisher 模块不获取或解析 OIDC token，也不执行 GitHub/Git/网络写入；它只把由外部可信验签适配器提供的最小 identity projection 与固定 policy、remote snapshot 和 candidate plan 逐项绑定。SQLite store 只保存 dispatch/request/result digest 与状态，单数据库文件并发仅允许一个 reservation。真实多副本部署仍需共享高可用唯一约束存储。

Final-SHA gate 将 PR head 与 `merge_group.head_sha` 视为不同 subject；任何 stale receipt、非 success、未知 check/producer 或 digest 不匹配都 `abstain`。新 workflow 在合入默认分支并被 Required Workflow Ruleset 固定前仍是 advisory，CODEOWNERS 文件在 Ruleset 启用前也不等于强制审批。

## Publisher Hardening 与治理激活预检

### Metadata

- scope: `project`
- status: `verified`
- tags: `github`, `publisher`, `governance`, `replay`, `fail-closed`
- keywords: `CandidateWritePlan`, `authorization_digest`, `receipt`, `ready-for-evaluate`, `advisory`
- modules: `ai_merge_platform/github/publisher.py`; `ai_merge_platform/github/replay.py`; `ai_merge_platform/github/governance.py`; `docs/contracts/ai-merge-github-governance.template.json`
- task_type: `implementation`, `security`
- source_paths: `ai_merge_platform/github/publisher.py`; `ai_merge_platform/github/replay.py`; `ai_merge_platform/github/governance.py`; `tests/unit/test_github_publisher.py`; `tests/unit/test_github_replay.py`; `tests/unit/test_github_governance.py`
- evidence: 2026-07-25 读取实现与安全契约；定向 publisher/governance/candidate-writer/replay/contract 单测通过 44/44。主任务完整 runner 记录为 unit 145/145、总退出 0、236.7 秒。
- verification: `py -3.12 -m unittest tests.unit.test_github_governance tests.unit.test_github_candidate_writer tests.unit.test_github_publisher tests.unit.test_github_replay tests.unit.test_platform_contracts -v`；`py -3.12 tools\\test_runner.py verify`。
- expires_when: publisher payload 字段、replay backend、治理投影、生产 gate 或 GitHub 控制面配置变化时。

Publisher 对候选计划、受信 identity projection、policy、remote state 和有效期生成并复核绑定摘要；完成
阶段再次验证 authorization digest 与精确 draft receipt。它不执行 HTTP、GitHub/Git、subprocess、凭据
读取或 OIDC/JWT 验签。身份投影和远端状态必须由未来、单独批准的受信适配器提供。

`evaluate_governance_activation_preflight` 是纯本地判定：只有唯一的 production gate 同时绑定
workflow/check/integration ID、覆盖 PR 与 merge-group、独立 Code Owner、Ruleset 与 merge queue 能力、
无 bypass、禁止 force/delete 并要求 final-SHA revalidation 时才返回 `ready-for-evaluate`。其 change
batch 不可直接发送至 GitHub API；真实 inventory、Ruleset 与生产 gate 仍为 `unverified`。
