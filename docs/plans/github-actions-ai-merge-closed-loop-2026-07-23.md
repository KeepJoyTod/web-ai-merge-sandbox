# GitHub Actions AI 合并闭环实施计划

日期：2026-07-23

## 目标

在一个待指定的 GitHub 仓库中建立“AI 提议 + 确定性验证 + 人工门禁”闭环。系统固定精确三方 Git 输入，AI 只能生成可审计的候选 patch 或弃权，验证与最终放行由隔离 CI、分支保护和 merge queue 的最终 SHA 重验决定。

本计划不授权 AI 直接 push、approve、merge，不写入生产系统，不把模型置信度当作通过条件。

## 已知边界

- `verified`：当前探索仓库包含 AI 合并证据包文档和研究报告，但不是目标业务仓库；当前没有可读取的目标仓库、构建命令、测试命令、AI 提供方或 GitHub 配置。
- `unknown`：目标仓库的默认分支、语言、测试矩阵、路径 owner、合规数据边界、模型网关和 GitHub 组织策略。
- `inference`：以下工作流以 GitHub Actions、GitHub merge queue 与一个组织批准的模型网关为目标；实现前需以目标仓库实际规则校准。

## 架构契约

```text
pull_request (无 secret)
  -> 固定 base / left / right / tree OID，生成证据包
  -> AI 生成 candidate.patch 或 abstain（受限权限、审计）
  -> 临时 worktree 应用候选，运行确定性验证
  -> 人工/code owner 审批
  -> merge_group 最终 SHA 重新验证
  -> 可信聚合检查 ai-merge-gate 显式 success
```

输入契约必须同时包含：

1. `base`、`left`、`right` 的完整 commit OID 与 tree OID；多个最佳 merge base、未固定 ref 或对象不可读时 fail-closed。
2. `base -> left` 和 `base -> right` 的结构化变更（含 rename/copy/delete/type-change）及其安全排除项。
3. 人工填写并经 owner 审核的 `intent`：目标、不变量、必须变化、验收检查、未知项与风险。
4. 合并策略、Git 版本、显式策略选项、相关 `.gitattributes` 与 allowlist 配置。
5. 检索得到的相关定义、调用点、测试、API/schema 与依赖上下文；输入内容一律是不可信数据。

候选输出固定为版本化 JSON Schema。顶层决策仅允许 `candidate | abstain`；需 owner 处理时使用 `decision=abstain` 和机器可读的 `reason_code=needs_owner`，避免旧消费者将未知枚举误判为成功。自然语言“正确”不构成结果。

每个候选必须携带可重算身份链：三方 commit/tree、`preimage_tree`、`result_tree`、`patch_sha256`、`patch_format`、Git object format、evidence manifest SHA-256、策略 digest、intent SHA-256/schema、源 Actions `run_id/run_attempt`、模型/prompt/retriever 版本和 artifact provenance。验证器从受控 `preimage_tree` 重算 `result_tree`；其中任一身份、摘要、对象格式、策略、审批或来源不一致时 fail-closed。

每条 AI claim 必须引用 `artifact_path`、artifact SHA-256、side、commit/tree、仓库相对路径及 line/blob range；引用路径必须处于 policy allowlist。intent 的两侧 owner 审核必须绑定相同三方 OID 和 intent SHA-256；任何 ref、intent、审批或未知项状态改变均使该审核失效。

## Part 0：目标仓库契约与风险分级

- 范围：确认默认分支、PR/merge queue 是否启用、语言与 build/test 命令、R0-R3 风险路径、CODEOWNERS、数据/secret 边界、模型网关和保留周期；把 R0 定义为版本化 allowlist 与 denylist，而非人工描述。
- 关键产物：`ai-merge-policy.yml` 契约、命令适配表、风险路径表、停止条件与责任人矩阵。R0 只允许明确的低风险路径/文件类型；workflow、构建、依赖锁、配置、权限、生成器输入、CODEOWNERS 和任何 `unknown` 一律排除。
- 依赖：目标仓库访问权限仅限读取；安全、CI、代码 owner 的书面确认。
- 验证：在目标仓库读取分支保护、现有 Actions、测试入口与 CODEOWNERS；用一个低风险 PR 人工核对分类。
- 推荐模型：`Sol`，原因是策略、权限与风险边界属于高价值跨系统决策。

## Part 1：三方证据采集与可重放身份

- 范围：实现 `pull_request` 只读工作流和收集器，固定 SHAs、唯一 merge base、双侧 diff、受控配置、intent、相关上下文和 artifact 哈希；生成 Git `merge-tree` 预演但不修改分支。
- 关键产物：`ai-merge-evidence` artifact、`manifest.json`、`preflight.json`、PR 状态摘要。
- 依赖：Part 0 的输入契约和路径排除规则。
- 验证：在临时分叉仓库覆盖 clean、文本冲突、rename/delete、multiple merge base、敏感文件与 ref 漂移；复算 artifact SHA-256。
- 推荐模型：`Terra`，原因是契约确定后主要是常规 Git/Actions 集成与测试。

## Part 2：受限 AI 提议器与候选协议

- 范围：实现模型网关 adapter、prompt 模板、上下文预算、JSON Schema 校验、注入隔离和带 reason code 的 `abstain` 路径；仅接受完整 candidate patch/tree、可重算身份链和证据引用。
- 关键产物：`ai-merge-proposal` workflow、版本化 prompt、候选 schema、模型审计记录和 PR 建议评论。
- 依赖：Part 1 artifact；组织批准的模型端点及最小 scoped secret。
- 验证：schema 不合格、截断、范围外文件、提示注入、模型超时、不明输出或任一身份摘要不一致均被拒绝；fork PR 无法访问模型密钥或执行带密钥的 PR 代码。
- 推荐模型：`Terra`，原因是工作边界明确，重点是接口、结构化校验和失败收敛。

## Part 3：隔离候选执行与确定性验证

- 范围：在无生产 secret 的临时 runner/worktree 应用候选，执行 parser/format、build、type/lint、双方既有测试、合并专用测试、SAST/secret/dependency/IaC 检查；输出与精确 candidate tree 绑定的结果。
- 关键产物：`ai-merge-verify` workflow、验证适配器、JUnit/SARIF/日志摘要、可复现失败 artifact。
- 依赖：Part 0 命令适配表、Part 2 候选协议。
- 验证：补丁应用失败、测试失败、超时、flaky、缺检查、范围外变更和安全扫描告警均不能产生通过状态；验证器必须从 candidate 绑定的 `preimage_tree` 重算 result tree，目标 SHA、tree、patch、intent、policy 或 artifact 身份不一致时 fail-closed。
- 推荐模型：`Terra`，原因是属于已有 CI 命令的可靠编排与测试补充。

## Part 4：人工门禁、可信聚合检查与 merge queue 重验

- 范围：配置分支保护/ruleset、CODEOWNERS 和审批独立性；实现只在所有内部检查对精确 SHA 显式 `success` 时成功的 `ai-merge-gate`；在 `merge_group` 上重新采集/验证最终队列 SHA。
- 关键产物：`ai-merge-gate` workflow、规则配置说明、审批/例外/失效策略和最小权限矩阵。
- 依赖：Part 1-3；组织管理员对规则和 merge queue 的明确授权。
- 验证：候选绑定的 preimage 与 `merge_group.head_sha` 不同即令原 candidate、验证和审批失效，必须在最终 SHA 上重新生成或转人工。故障注入 stale SHA、`skipped`/`neutral`、未知 status publisher、审批过期、队列变动、管理员绕过与缺失 code scanning；所有异常均转人工且 gate 非 success。
- 推荐模型：`Sol`，原因是 GitHub 状态语义、权限和最终上线门禁需要高风险质量把关。

## Checkpoint A：建议模式

- 不给 AI 远端写权限，不自动应用到 PR，不改变任何合并结果。
- 对历史合并和新 PR 分开执行影子回放；每条记录至少包含三方 OID、candidate tree、final merge group SHA、policy/model/prompt/retriever/verifier 版本、风险决策、AI/人工决策、检查结果与 oracle 标签时间。
- 指标分母为所有 `auto_eligible` 候选，另报全部 PR；false accept 必须由独立行为/意图/安全 oracle 或事后人工复核确认。权重、门槛、95% 单侧方法、7/30 天归因窗口和标签迟到处理均在 policy 中预注册；无标签或标签未成熟保持 `unknown`，不能计为正确或推动下一阶段。
- 达不到预先定义的严重度加权错误接受阈值，或审计链不完整时，不进入下一阶段。

## Part 5：离线回放、红队与效果度量

- 范围：构建按语言、风险、冲突类型分层的历史 merge 回放集；对比 Git `ort`、无 AI 门禁和 AI 建议；演练 prompt injection、secret、恶意 diff、长上下文、空输出与工具故障。
- 关键产物：评估数据字典、回放 runner、风险分层指标、红队用例、版本化评估报告。
- 依赖：Part 1-4 的可重放 artifacts 和确定性验证。
- 验证：报告 auto-accept precision、严重度加权错误接受率、abstain/人工升级率、验证覆盖、p95 延迟和成本；不得用文本匹配率替代行为正确率。
- 推荐模型：`Luna`，原因是回放编排、分桶和结构化统计规则稳定；高风险结论由 Part 6 复核。

## Part 6：受控推广、运行手册与持续复核

- 范围：先在版本化 R0 规则命中的低风险变更试点受控自动接受，其余风险保持人工；建立停用开关、告警、回滚、模型/提示/工具版本漂移重评和事后抽检。
- 关键产物：试点准入门槛、on-call runbook、审计保留策略、周/月度质量看板与回退流程。
- 依赖：Checkpoint A、Part 5 的代表性证据、无未决高风险发现、组织审批。
- 验证：canary 使用预注册的 PR 数/时间上限；每个自动接受在约定工作日内由非候选生成者、非作者复核三方差异和 intent。抽检遗漏/超时暂停扩展；发现错误时立即停用、阻止后续队列、标记同版本历史 auto-accepts，并按 runbook 通知 owner、决定 revert/hotfix 和跟踪 7/30 天结果。
- 运行时为模型端点/版本、prompt、检索索引快照、Git/runner/action digest、policy 与验证命令镜像生成不可变 release ID。任一字段变化即创建新 cohort，停止自动接受，直至固定 holdout、红队和样本阈值重新满足。身份错配、gate 绕过、审计链断裂、secret、R2/R3 被误纳入或任何严重 false accept 为 hard-stop；覆盖不足、95% 上界越阈、漂移、抽检逾期或不可复现率超阈为 quality-stop，退回建议模式。
- 推荐模型：`Sol`，原因是推广阈值、事故成本和最终风险接受需要跨系统判断。

## 工作包与协作记录

- `github_actions_security_reviewer`：只读核对事件触发、权限、fork PR、secret 与 merge queue 设计；允许修改文件：无；产物：带证据的安全边界建议；验收：静态审查本计划与研究报告；依赖：本计划初稿。
- `merge_contract_reviewer`：只读核对三方输入、intent、候选 schema、abstain 与 artifact 身份契约；允许修改文件：无；产物：最小字段和 fail-closed 条件清单；验收：静态审查本计划与证据包文档；依赖：本计划初稿。
- `rollout_metrics_reviewer`：只读核对影子模式、评估指标、推广门槛与回滚；允许修改文件：无；产物：指标与停止条件建议；验收：静态审查本计划与研究报告；依赖：本计划初稿。
- 主 Agent：独占 `知识库/docs/plans/github-actions-ai-merge-closed-loop-2026-07-23.md`，负责架构决策、文件整合、冲突处理、最终验证和对用户结论负责。
- 回传格式：每个工作包必须列出已读证据、建议、实际命令与观察、未解决风险，并标注 `inference`、`unverified` 或 `unknown`；主 Agent 不将回传本身视为已验证事实。

## 关键依赖图

```text
Part 0 -> Part 1 -> Part 2 -> Part 3 -> Part 4 -> Checkpoint A -> Part 5 -> Part 6
```

Part 5 的回放夹具可在 Part 2-4 实现后并行补充，但其准入结论必须在 Part 4 的最终 gate 语义固定后作出。

## 目标仓库文件清单（实施时确定）

- `.github/workflows/ai-merge-evidence.yml`
- `.github/workflows/ai-merge-proposal.yml`
- `.github/workflows/ai-merge-verify.yml`
- `.github/workflows/ai-merge-gate.yml`
- `.github/ai-merge-policy.yml`
- 目标仓库的测试/构建适配脚本与对应测试文件

## 不可接受的捷径

- 不使用 `pull_request_target` checkout 或执行不可信 PR 代码后再读取模型 secret。
- 不允许候选生成者批准自身结果、写入默认分支或满足独立审核。
- 不把 `clean`、模型置信度、`skipped`、`neutral`、单次构建成功或文本匹配当作“合并正确”。
- 不跳过 `merge_group` 对最终 SHA 的重验。

## 实施前需由用户/组织确认

1. 目标 GitHub 仓库和默认分支。
2. 模型提供方/网关、允许发送的数据范围和 secret 管理方式。
3. 必跑的 build/test/security 命令、可接受耗时与 flaky 处理规则。
4. R0-R3 风险路径、CODEOWNERS、审批人数和管理员绕过策略。
5. merge queue、branch ruleset 与 GitHub App/status publisher 的管理员权限范围。
