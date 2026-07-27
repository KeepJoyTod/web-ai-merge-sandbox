# AI Merge Candidate Writer Plan Contract

## Status

`locally implemented and verified; external publishing not implemented`（2026-07-25）。
本契约定义 Part 5.2 在调用任何 GitHub API 之前产生的纯内存、可审计 candidate
write plan。当前没有 GitHub App、bot fork、token、API adapter、候选分支或 draft PR
的实现或真实运行证据。

## Purpose and boundary

候选写入计划器只在受信 maintainer 显式 dispatch、Shadow handoff 为 `ready` 且
VerificationReport 为完整 `success` 时，将已验证的 candidate 投影为一个确定性的
write plan。该计划不等同于授权；它只能交给未来另行批准、最小权限的发布适配器。

计划器不得调用 GitHub、网络、子进程、Git 命令或仓库代码，不得读取 token、secret、
环境变量、配置文件或原始 artifact，也不得创建或更新 ref、branch、PR、check、comment、
label、status 或 merge queue 条目。

## Required inputs and immutable bindings

所有输入均为已验证后传入的有界数据。接收方必须重新验证格式、canonical digest 和
下列逐项绑定；分支名、浮动 ref、仅显示名称或调用方声称的 digest 都不能替代精确值。

1. **Trusted dispatch**：当前纯规划器只接受 `workflow_dispatch`、格式受限的
   `trigger_actor`、唯一 `dispatch_id`、UTC `dispatch_timestamp` 与由未来受信控制面
   注入的 `trigger_is_maintainer=True`。repository identity、PR number、base ref、base
   SHA 与 head SHA 来自下述 Shadow handoff。规划器不能自行证明 actor 的 GitHub 身份、
   allowlist、dispatch 来源、时效或未重放；未来受信 workflow/publisher 必须先验证这些
   属性。匿名、fork、普通 PR event、`repository_dispatch` 或未绑定 request ID 的输入均
   不受信。
2. **Shadow handoff**：`status=ready`、无 reason code，并含与 dispatch 一致的
   upstream repository identity、PR number、base ref/base SHA、head SHA、
   `candidate_digest` 和 `verification_report_digest`。
3. **Candidate and evidence**：candidate 必须为 `decision=candidate`，并完整绑定唯一
   `base / left / right` commit/tree、`preimage_tree=left.tree`、`claimed_result_tree`、
   patch SHA-256、`evidence_manifest_digest`、`intent_digest` 和 `policy_digest`。
   `left.commit` 必须等于 dispatch head SHA，`right.commit` 必须等于 dispatch base SHA。
4. **Verification report**：报告必须为 `status=success` 且无 reason code，来自受信
   verifier，并绑定同一 `candidate_digest`、B/L/R、candidate patch SHA-256、claimed 和
   observed result tree、evidence/intent/policy digest。报告 digest 必须等于 Shadow
   handoff 的 `verification_report_digest`。
5. **Write destination**：明确给出 upstream identity 与唯一 target base branch，以及
   专用 bot fork identity。upstream identity、目标分支和 bot fork identity 都必须与
   受信控制面配置精确相等；bot fork 必须不同于 upstream，且 plan 不携带任何凭据或 URL。

## Ready decision and deterministic plan

仅当当前规划器可验证的上述全部条件成立时，输出 `ready` write plan。时效、重放、
控制面 allowlist 与路径风险分类不由本纯函数判定，必须在未来 publisher 的受信边界
fail-closed。plan 只能包含最小化的下列字段：

- `upstream_repository_identity`、`target_base_branch`、PR number 和固定 base/head SHA；
- `bot_fork_repository_identity`；
- 完整的 `candidate_digest`、`verification_report_digest`、`evidence_manifest_digest`、
  patch SHA-256、intent/policy digest、B/L/R commit/tree、parent=`left.commit`、
  expected result tree；
- 唯一 `dispatch_id`、`dispatch_timestamp` 与受信控制面投影的 maintainer identity；
- 确定性 candidate branch：`<candidate_branch_prefix>/<CANDIDATE_DIGEST_12>`；
- draft PR target：upstream 的 `target_base_branch`；draft PR 标题：
  `AI Merge candidate <CANDIDATE_DIGEST_12>`。

`<CANDIDATE_DIGEST_12>` 是完整小写 SHA-256 digest 的前 12 字符。计划器必须从经验证
字段重新计算 branch 和 title，而不是接受调用方给出的 ref 或标题。输出不得包含 patch
内容、源码、prompt、模型响应、原始事件、日志、绝对路径、URL 或任何凭据。

未来 publisher 在真正写入前必须再次读取远端并验证：上游 target base SHA 与 plan 一致、
fork branch 不存在或其 parent/diff/result tree 完全相同、candidate patch 应用后 tree 等于
expected result tree，draft PR 的 head/base/title/正文摘要均与 plan 一致。任一不一致不得
覆盖，必须停止并记录受控 `abstain`/conflict。

## Fail-closed abstain

下列任一项在当前纯规划器中必须产生最小化 `abstain`，不产生 write plan，也不触发
外部写入：

- dispatch 不是 `workflow_dispatch`、`trigger_is_maintainer` 不是严格 `True`，或 actor、
  dispatch ID、UTC timestamp 缺失或畸形；
- Shadow handoff 非 `ready`，其 event、candidate/report digest 与 dispatch 不一致，或任一
  输入缺失、畸形、不可 canonicalize 或疑似篡改；
- candidate 非 `candidate`、报告非受信 `success`、B/L/R、preimage/result tree、patch、
  evidence、intent 或 policy 绑定不一致；
- upstream、base branch、bot fork 或控制面配置输入畸形，或者 bot fork 与 upstream 相同；
- branch/title 推导失败，或任何外部状态不能在发布器写入前重新验证。高风险/敏感路径、
  未知风险、旧 policy、重复 dispatch、过期 dispatch 或 allowlist/source 不可信必须由
未来 publisher 的受信控制面拒绝，不能因本地 plan 为 `ready` 而放行。它还必须拒绝
allowlist/source/request ID 未受信、目的地不属于已批准 bot fork、风险级别或控制面配置
未知的请求。

`ready` 只表示可由未来适配器尝试发布草稿候选，不授予合并、审批、Ruleset bypass、
merge queue 或上游 contents write 权限。retry 必须重新固定 dispatch、B/L/R、candidate
和 verification report；不得复用 stale plan。

## Prohibited authority

本阶段及未来 publisher 的权限边界如下：

1. 上游仓库保持 `contents: read`；候选分支只允许写入专用 bot fork。
2. 候选 PR 必须为 draft；AI/bot identity 不能审批、合并、修改 Code Owner、Ruleset、
   required checks 或 merge queue。
3. 不允许模型/生产 secret、默认开放网络、来自 PR worktree 的 workflow/action/Makefile
   或未经隔离的代码执行进入此阶段。
4. 真实 GitHub App 创建/安装、权限授予、bot fork 创建、token/OIDC 交换和 API adapter
   都超出本契约，必须在下一阶段展示精确权限与写入对象后获得单独批准。

## Acceptance criteria

实现计划器时至少应有定向测试证明：

1. 对同一有效输入重复调用产生字节等价的 `ready` plan，branch/title 严格遵循本契约。
2. 未授权 dispatch、非 ready Shadow、非 success/非受信 report、stale B/L/R、digest 或
   tree mismatch、未知 bot fork、畸形 dispatch ID/timestamp 均只得到 `abstain`；敏感/未知
   风险、allowlist/source、时效与重复 dispatch 的拒绝由未来 publisher 的集成测试覆盖。
3. 运行测试期间不发生网络、GitHub API、子进程、Git 命令、token/secret/环境变量读取或
   任意外部写入；可通过依赖注入拒绝或 monkeypatch 断言。
4. API publisher 的集成测试只能在额外批准后于 Sandbox 执行，并要证明远端写入前后的
   parent/diff/manifest/report 绑定；本契约的单元测试不得将模拟成功当作 GitHub 成功证据。

## External state not yet verified

- 专用 bot GitHub 身份、fork 名称/可见性和 GitHub App 安装 ID 为 `unknown`。
- App 的精确最小权限、token/OIDC 获取路径、API adapter、fork 写入和 draft PR 创建为
  `unverified`。
- Sandbox 对 fork 写入、真实 candidate artifact 获取、隔离 verifier 结果发布、required
  check、Code Owner 与 merge queue final-SHA 复验均为 `unverified`。

本契约只建立 fail-closed 的本地规划边界，不能被当作生产发布或自动合并已完成的证据。
