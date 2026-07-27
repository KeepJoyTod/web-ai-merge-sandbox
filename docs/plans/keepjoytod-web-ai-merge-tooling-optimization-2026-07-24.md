# KeepJoyTod/web AI Merge 工具化优化计划

日期：2026-07-24
状态：`proposed`。本计划只优化本地设计与实施顺序，不授权创建 GitHub App、bot fork、secret、规则、分支、PR 或自动合并。

## 目标

保留现有 `base / left / right` 证据包、内部自部署模型、专用 bot fork、Makefile、Shadow 起步和人工门禁；用现有成熟工具承担其擅长的职责，减少自建合并逻辑和平台治理逻辑。

最终架构：

```text
GitHub PR / fixed B-L-R
  -> git merge-tree / ort (deterministic baseline)
  -> Mergiraf (eligible file only, optional structural candidate)
  -> internal model (bounded candidate or abstain)
  -> isolated verifier + Makefile targets
  -> GitHub required checks + CODEOWNERS
  -> Merge Queue merge_group final-SHA revalidation
  -> human merge decision
```

AI 永远不直接合并、不批准、不改 ruleset；无论 Git 或 Mergiraf 是否 clean，都必须通过后续验证。

## 已确认基础与优化取舍

| 已有/已选能力 | 保留与优化 |
|---|---|
| `ai_merge_bundle` 的精确 B/L/R、唯一 merge base、fail-closed 证据 | 保留为所有候选的唯一输入身份；不重新实现三方快照或 diff 收集。 |
| Git `ort` / `merge-tree` | 作为唯一通用三方基线和 preflight；不自研文本合并算法。 |
| Mergiraf | 作为可选结构化候选生成器，不替代 Git，也不作为自动放行条件。仅运行已验证支持的文本文件类型，固定版本/二进制摘要。GPL-3.0 许可需在组织法务确认后再纳入生产镜像。 |
| 内部自部署模型与本地 fake transport | 扩展为受限 proposal adapter；只输出严格 JSON 的 unified diff 或 `abstain`，不允许工具调用、GitHub token、网络或任意命令。 |
| Makefile 统一入口 | 从“占位 target”改为每个 target 有真实命令、超时、输入范围和失败语义；未实现 target 不得变成 required check。 |
| GitHub Actions / CODEOWNERS / Merge Queue | 直接采用平台原生能力：审批、required check、队列和 `merge_group` 最终 SHA 重验，不自建审批或队列。 |
| 专用 bot fork | 候选 patch 只写 bot fork；上游仓库始终禁止 contents write。上游 draft PR 只能由 maintainer 明确触发创建。 |

## 优化后的控制面

| 层 | 采用工具 | 自建最小职责 | 不做的事 |
|---|---|---|---|
| 输入与基线 | Git `merge-base`、`merge-tree` | identity/provenance policy、artifact digest | 不重写 Git 三方 merge。 |
| 结构化候选 | Mergiraf（可选） | eligibility、版本固定、diff 范围检查 | 不把 Mergiraf 的 clean 视为正确。 |
| AI 候选 | 内部模型网关 | strict schema、预算、abstain、patch precheck | 不让模型执行 shell/GitHub/CI。 |
| 验证 | ephemeral self-hosted runner、Makefile | detached worktree 生命周期、结果 tree 绑定、证据汇总 | 不在 GitHub-hosted runner 执行不可信候选代码。 |
| 治理 | GitHub Rulesets、CODEOWNERS、Merge Queue | `ai-merge-gate` 聚合 check | 不自建审批/队列系统。 |
| 审计 | GitHub artifact/Checks + 内部结构化事件 | digest、版本、SHA、命令摘要 | 默认不持久化原始 prompt/response 或源码。 |

## Part 0：完成 Shadow Bootstrap 与平台事实冻结

范围：先由仓库 owner 合入当前只读 Shadow bootstrap PR；随后以新的无害 PR 验证 `pull_request_target` 由默认分支定义并产生 check-run。只读收集 `main` 的 Ruleset、CODEOWNERS、required checks、Merge Queue 与 bypass 配置。

关键产物：可信 Shadow check、平台配置快照、owner 确认的 required-check 清单。

依赖：当前 draft PR 的人工审阅与合入。

验收：新 PR 的 static check 不 checkout/执行 PR worktree；未取得管理员读权限的字段保持 `unknown`，不推断为“未启用”。

推荐模型：`Luna`。工作是固定配置审计和状态归档。

## Part 1：将 Makefile 变成真实验证契约

范围：依据 `KeepJoyTod/web` 现有命令，逐个实现和验证 `build`、`lint`、`type-check`、`unit-test`、`integration-test`、`semantic-check`。每个 target 定义允许路径、依赖服务、最长时限、产物格式和失败语义；`api-test-collect` 保留为诊断，不升级为行为测试。

关键产物：版本化 Makefile、命令清单、JUnit/SARIF/文本摘要适配器。

依赖：Part 0 中 CI owner 对实际命令、镜像和依赖源的确认。

验收：每个 target 至少有一个真实失败 fixture 和成功运行记录；未实现命令无法伪造绿色；候选验证只通过 `make <target>` 调用。

推荐模型：`Terra`。以现有项目命令为边界的常规实现与测试。

## Part 2：接入 Git 与 Mergiraf 的候选阶梯

范围：在现有 detached worktree verifier 中增加 candidate ladder：先记录 `merge-tree` 结果；仅当路径、文件类型、大小、语言支持、无禁止配置且法务允许时运行固定版本的 Mergiraf；其余直接跳至模型或人工。

关键产物：`candidate_source=git|mergiraf|model|abstain`、Mergiraf eligibility、二进制/版本 digest、原始候选 tree 和统一 diff 审计。

依赖：Part 1 的 worktree 内 Makefile 验证和 Mergiraf 许可确认。

验收：顺序敏感、二进制、rename/delete、custom merge driver、`.github/**`、lockfile、SQL/迁移与范围外路径均 fail-closed；Mergiraf 可疑输出回退冲突/`abstain`；其结果与 Git/model 候选一视同仁地进入验证。

推荐模型：`Sol`。涉及 Git 语义、许可证、风险策略和隔离边界。

## Part 3：将内部模型收紧为可替换 proposal adapter

范围：保留现有 fake transport 测试 seam，定义生产 transport 仅支持 mTLS、服务身份、egress deny、固定模型版本和请求上限。输入为脱敏 B/L/R evidence、受控上下文和 intent digest；输出为 schema-validated JSON 中的单个 patch 或 `abstain`。

关键产物：模型卡、输入/输出 JSON schema、超时/截断/重试 policy、模型/提示/digest provenance。

依赖：Part 2 的 candidate protocol 和安全 owner 对数据边界确认。

验收：unknown、敏感路径、预算超限、transport 异常、schema/patch 失败都不调用后续 writer；模型不会看到 token、CI 日志、部署/工作流、lockfile 或生产网络。

推荐模型：`Sol`。模型安全边界和数据治理属于高风险设计。

## Part 4：构建隔离验证池与统一 gate

范围：采用短生命周期 self-hosted runner 或隔离 Kubernetes Job，默认禁止公网和生产凭据；依赖通过内部 package mirror 注入。候选 patch 在同一个 detached worktree session 内应用、计算 observed result tree、运行 Part 1 的 Makefile targets。

关键产物：runner 镜像 SBOM、default-deny 网络策略、资源/超时限制、结果 tree 绑定、`ai-merge-verify` 结构化报告与 `ai-merge-gate` 聚合 check。

依赖：Part 1、Part 3、CI/SRE owner 及内部依赖镜像。

验收：所有 check 在 candidate worktree 中运行；无 `GITHUB_TOKEN`/模型凭据；超时、flaky、缺失产物、非零退出、tree/SHA/digest 不匹配均显式失败；聚合 check 仅接受每个必要项的显式 `success`。

推荐模型：`Sol`。容器隔离、凭据边界、供应链与最终 gate 风险高。

## Part 5：采用 GitHub 原生治理，而非自建合并平台

范围：配置真实 CODEOWNERS、Ruleset/branch protection、可信 Check 发布者和 Merge Queue。CI 同时触发 `pull_request` 与 `merge_group`；`merge_group` 使用队列实际 SHA 重新执行验证，不复用 PR head 结果。

关键产物：`ai-merge-evidence`、`ai-merge-verify`、`ai-merge-queue-verify`、`ai-merge-gate` 的清晰职责，以及 R0/R1+ 审批矩阵。

依赖：Part 0 平台事实冻结，Part 4 verifier，仓库 owner 的一次性外部写入批准。

验收：`skipped`、`neutral`、缺失、未知发布者或陈旧 SHA 都不能满足 `ai-merge-gate`；所有 R1+ 和高风险路径强制 Code Owner；管理员 bypass 政策由 owner 明确记录；候选没有自动 merge 权限。

推荐模型：`Terra`。平台配置与工作流联调边界清晰，但必须由人审批外部写入。

## Part 6：bot fork 的人工触发 Candidate PR

范围：只在 maintainer 显式触发且 Part 4 成功后，由 bot fork 写 candidate branch；将 B/L/R、candidate tree、验证报告和风险摘要关联到上游 draft PR。首期 R0 也保持人工合入。

关键产物：fork-only writer、不可变 candidate manifest、stale-input 自动失效、关闭/撤销 runbook。

依赖：Part 5 的权限和审批规则，候选 fork 实际创建与可见性确认。

验收：上游 contents write 永远不存在；base/head/queue SHA 变化使候选和批准失效；高风险或任何 `abstain` 不创建候选 PR。

推荐模型：`Terra`。以明确的 GitHub API 权限和既有契约实现。

## Part 7：回放、Shadow、Advisory 与 R0 试点

范围：以历史合并回放建立 Git-only、Git+Mergiraf、AI candidate 的对照；再经历 Shadow 和 Advisory。仅在预注册阈值、on-call、kill switch、持续抽检和双人批准到位时，评估极窄 R0 的自动接受资格。

关键产物：评估集、分层指标、错误复盘、模型/工具版本回归集、停止开关演练。

依赖：Part 0-6 完整闭环。

验收：报告 auto-accept precision、严重度加权错误接受率、coverage、abstain、验证失败和合并后回归率；不得用文本相似度、build pass 或单一模型置信度宣布生产正确率；R1+ 永远人工。

推荐模型：`Sol`。统计阈值、错误代价和上线决策需要高风险质量把关。

## 关键检查点

1. Part 0 后：Shadow 可信，但不执行 PR 代码。
2. Part 1-2 后：验证命令真实可用，Git/Mergiraf 只生成候选。
3. Part 3-4 后：模型与不可信候选都在无凭据、可审计隔离环境中受控。
4. Part 5-6 后：GitHub 本机治理和 bot fork 权限均经 sandbox 验证。
5. Part 7 后：只有组织自己的回放与 Shadow 数据可决定是否扩大自动化。

## 明确不做

- 不用 GitHub Copilot、Codex、Cursor 或 Claude Code 的通用 agent 能力直接替代验证器。
- 不在 GitHub-hosted runner 中执行不可信 candidate build/test 后声称已隔离。
- 不将 Mergiraf、MergeBERT、DeepMerge 的论文/项目指标称为 `KeepJoyTod/web` 正确率。
- 不在上游仓库安装 contents-write token，不让 AI approve、merge 或修改规则。
- 不在 Makefile target 尚未真实实现时将其设为 required check。

## 当前需要 owner 确认的输入

1. Mergiraf GPL-3.0 是否允许进入内部 runner 镜像；不允许时 Part 2 只保留 Git + model/abstain。
2. GitHub Merge Queue、Ruleset、CODEOWNERS 和管理员 bypass 的实际配置与责任人。
3. Makefile 所需的真实 test 服务、内部 package mirror 和最大执行时限。
4. bot fork 的实际名称/可见性，以及 maintainer-trigger 的候选 PR 流程。
5. 内部模型网关的 mTLS、零保留、网络隔离、模型版本和 on-call 责任。

## 参考依据

- 现有基础与边界：[下一阶段计划](keepjoytod-web-ai-merge-next-phase-plan-2026-07-23.md)、[ADR-001](../decisions/ADR-001-ai-merge-keepjoytod-web.md)、[Shadow policy](../contracts/keepjoytod-web-ai-merge-policy.shadow.toml)。
- 平台门禁：[GitHub Merge Queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)、[GitHub Code Owners](https://docs.github.com/en/enterprise-cloud@latest/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)。
- 开源结构化合并：[Git merge-tree](https://git-scm.com/docs/git-merge-tree)、[Mergiraf](https://codeberg.org/mergiraf/mergiraf)。
