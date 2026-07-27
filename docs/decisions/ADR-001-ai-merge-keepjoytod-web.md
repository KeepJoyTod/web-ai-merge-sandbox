# ADR-001: KeepJoyTod/web AI Merge Shadow 运行边界

## Status

Accepted for local Shadow preparation and recommended production defaults. GitHub workflow, App、branch、PR、Check、ruleset 或 secret 的外部写入尚未执行。

## Date

2026-07-23

## Context

目标仓库为 `KeepJoyTod/web`，默认分支 `main`。Part 0 审计固定的 commit 为 `05f660bcf5964ad4a3a21d351f647a5a8541bbf2`。已有 workflow 能编译后端并构建两个前端，但没有 `merge_group`，标准 CODEOWNERS 路径不存在，且现有第三方 Actions 尚未固定到完整 commit SHA。

用户确认 Shadow 起步、内部自部署模型、专用 bot fork、Makefile 统一入口和高复杂度人工兜底。该决定覆盖此前“主仓库 `bot-merge/*` 写分支、不使用 fork”的旧方案。

## Decision

1. 初始运行模式为 `shadow`。它只能生成审计记录、`abstain` 或 candidate artifact；不得写 bot fork、创建 PR/Check/status、进入 merge queue 或自动合并。
2. 未来人工触发 candidate 时，写入身份仅安装在专用 bot fork 或候选仓库；上游仓库身份保持只读。GitHub App 的 repository contents write 不得安装在上游仓库，因为它不能由分支前缀可靠降权。
3. 首期模型是内部自部署模型。模型 job 仅接收 collector fail-closed 筛选的三方 identity、路径闭包、脱敏文本和 digest；它不执行 PR/candidate/artifact 代码。默认拒绝将环境、部署、SQL、锁文件、二进制、CI log 或未脱敏源发送给模型。
4. `Makefile` 将成为 future candidate verifier 的唯一命令入口，但当前仅 `make build` 可以映射到已审计的后端 compile 与两个前端 build。`lint`、独立 `type-check`、`unit-test`、`integration-test` 和 `semantic-check` 在有可执行实现、owner 和失败语义前不得标为 required。
5. 高复杂度、未知依赖、后端/管理端/配置/工作流/锁文件或路径闭包外候选必须 abstain，并交由人工 Code Owner。首期 R0 仅预留 `frontend/src/components/**`，但 Shadow 模式不启用自动接受。
6. hard-stop 由 Tech Lead 与 SRE on-call 角色共同负责。24 小时合并回滚率大于 5% 或一例 AI 直接导致的 P0 事故时，必须切换为 `disabled`；P0 响应/恢复目标分别为 15/30 分钟。具体人员、恢复双人批准和告警集成待确认。

## Consequences

- 需要先为目标仓库新增并验证 Makefile targets，不能把现有的 `pytest --collect-only` 称为 integration test。
- 需要创建并维护 CODEOWNERS，冻结 required checks 与 merge queue/ruleset 后，才能进入 advisory/candidate branch 阶段。
- 模型、候选验证和 GitHub 写入身份分离；verifier 不持有模型或生产 secret，所有 checks 在 candidate 的临时 detached worktree 中运行。
- 原始 Prompt/Response 的保留政策仍未冻结：关键决策方案同时提出“CI 落盘后立即删除”和“保留 30 天”。在此矛盾被 owner 明确裁决前，Shadow 实现默认不持久化原始 Prompt/Response，仅允许结构化、无源码的审计元数据。

## Alternatives Considered

### 主仓库 `bot-merge/*` 分支

拒绝。上游仓库 contents write token 不能可靠限制为分支前缀；泄露后风险超出 Shadow 和最小权限边界。

### 立即要求全量 lint/test/E2E

拒绝。当前审计只证明 build/compile 与 API 测试收集；将未实现命令设为 required 会造成虚假绿色或不可操作的 gate。

### Cloud LLM

未选择为首期方案。若未来启用，须单独 ADR 明确 DPA、零数据保留、区域、TLS、鉴权和删除证据。

## Recommended Defaults

1. 候选仓库使用 `KeepJoyTod/web-ai-merge-candidates` 作为专用候选仓库；它与上游 `KeepJoyTod/web` 分离，只有 candidate writer 身份可写。若组织必须使用 GitHub fork，先验证可见性和跨仓库 draft PR 能力，再安装 App。
2. 预留 `.github/CODEOWNERS` 的三类团队：`@KeepJoyTod/web-maintainers`、`@KeepJoyTod/frontend-owners`、`@KeepJoyTod/backend-owners`。这些是待组织确认的推荐 team slug，不是当前仓库已存在的事实。
3. 低风险候选需要 1 名匹配 Code Owner，高风险/跨模块候选需要 2 名；后端、管理端、配置、workflow、依赖和未知变更永远人工处理。
4. required checks 推荐为 `ai-merge-evidence`、`ai-merge-verify`、`ai-merge-queue-verify`、`ai-merge-gate` 以及实际存在且固定 SHA 的 `deployment-check`。`ai-merge-proposal` 只发布 artifact，不作为成功 gate。
5. 内部模型部署在独立 Kubernetes namespace，使用 mTLS/service identity，默认 egress deny；proposal worker 不挂载生产 secret，模型请求和原始响应不落盘。结构化审计元数据保留 90 天，candidate/verification digest 保留 1 年，原始 Prompt/Response 默认零持久化。
6. Makefile target 推荐为 `build`、`type-check`、`lint`、`unit-test`、`integration-test`、`semantic-check`、`api-test-collect`；每个 target 必须有真实命令、固定 timeout、输入/输出摘要和不变量证明后才能进入 required checks。当前只有 `build` 有目标仓库命令证据。

## Remaining Owner Inputs

1. 确认候选仓库实际创建方式和可见性。
2. 将推荐 team slug 替换为真实 GitHub team/用户身份。
3. 确认内部 Kubernetes 模型网关的 namespace、service identity、TLS 证书管理和 on-call 组。
4. 确认组织是否接受上述 required check 名称和 1/2 名审批规则。
