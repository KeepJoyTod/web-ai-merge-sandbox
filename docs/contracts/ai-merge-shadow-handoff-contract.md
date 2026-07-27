# AI Merge Shadow Handoff Contract

## Status

`partially verified locally + sandbox static smoke`（2026-07-25）。本契约规定
Sandbox Shadow 编排中各阶段制品的只读交接边界。已验证私有 Sandbox 中由
默认分支定义的 `pull_request_target` 静态 Git check 可在后续文档-only PR 上
成功运行；它不代表 GitHub App 安装、OIDC 或签名验证、evidence/candidate/report
artifact handoff、required check 或 merge queue 配置已经完成，后者仍为
`unverified`。

## Purpose and non-goals

Shadow 只读取一个精确 PR 事件及其受控制品，产生本地审计结果、`candidate`
或 `abstain`。它不是合并授权，也不得创建分支、PR、check/status、评论、tag，
不得进入 merge queue，更不得自动合并。

该阶段没有外部写入：上游仓库 contents、fork、GitHub Checks/Statuses、Actions
artifact、对象存储、模型服务和生产系统均不应被此 handoff 写入。任何未来需要
写入的流程必须另有明确的身份、权限、事件和审批契约，不能复用本契约放宽边界。

## Trusted-base and fork boundary

1. `pull_request_target` 类 trusted-base 静态流程只能使用默认分支定义的 workflow
   与受信 Git 操作；不得 checkout、解释、执行或安装 PR worktree 中的任何代码、
   `Makefile`、依赖或 action。
2. 普通 `pull_request` 和 fork PR 的事件处理无模型 secret、无 write token、无
   可用于外部写入的身份。没有这两项隔离保证时，事件只能得到 `abstain`。
3. trusted-base 静态检查不等同于 candidate build/test/security 验证；后者只能在
   Part 4 定义的 detached、default-deny verifier 中进行。
4. 第一次将 trusted-base workflow 合入默认分支前，bootstrap PR 本身没有对应
   check-run 不是成功或失败证据。合入后必须以新的无害 PR 验证真实 check-run，
   才能评估 required check；本契约不把该验证假定为已完成。

## Immutable handoff bindings

每个阶段都必须携带可 canonicalize 的 schema/version、SHA-256 digest、受控
producer identity 和生成时间，并至少绑定以下值：

1. `repository_identity` 与精确 Git `base`、`left`、`right` commit/tree；其中
   `left` 是该 PR 的固定 head，`right` 是目标分支当前固定 head，`base` 是唯一
   允许的共同起点。任何交接不得以分支名、浮动 ref 或事件载荷中的未复核 SHA
   代替这些对象。
2. `evidence_manifest_digest`、`intent_digest`、`policy_digest` 和
   `candidate_digest`。candidate 必须引用同一 B/L/R、evidence、intent、policy，
   其 patch digest、claimed result tree 和 source/版本摘要必须可复核。
3. `verification_report_digest`。报告必须绑定 candidate、evidence、intent、
   policy、B/L/R、observed result tree、runner profile、check receipt 摘要和
   verification producer；它不能脱离 candidate 单独被当作放行信号。
4. 每一个 producer/run 的受信身份、受控状态和输入 digest。生产实现还必须让
   签名或 OIDC 身份证明与相应制品 digest 绑定；当前没有已验证的签发者时，
   producer 为 `unknown`。

接收方必须重新 canonicalize 并重算全部可本地重算的 digest，再逐项比较绑定值。
只接受完整、唯一且语义一致的制品链；不允许用后来的 PR head、目标分支 head、
policy 或模型版本替换已绑定值。

## Fail-closed state machine

唯一允许继续到下一阶段的状态是完整绑定、身份受信且当前仍有效的输入。以下任一
情况必须停止处理并产生受控 `abstain`，不得生成 candidate、触发模型或外部写入：

- 事件 SHA、B/L/R、repository identity、target branch 或 policy revision 已
  stale，或在读取、候选、验证、交接之间发生漂移；
- manifest、candidate、report、签名、artifact digest 或 tree identity 不匹配，
  缺失、重复、无法解析或疑似篡改；
- producer、签名/OIDC 断言、制品来源、工具/runner profile、required check
  receipt、风险分类或数据保留状态为 `unknown`、超时、跳过或不受信；
- fork 权限边界、token/secret 隔离、trusted-base workflow 来源、事件类型、路径
  范围或隔离 verifier 状态不满足本契约。

`success` verification report 仅描述已验证的受控输入，仍不授予 GitHub 合并或写
权限。任何 retry 都必须重新固定 B/L/R 并从证据链起点重新验证；不得复用 stale
candidate 或报告。

## Raw-data minimization and retention

Shadow handoff 只允许传递完成绑定所需的 digest、受控状态码、计数、schema/version、
相对 artifact kind、Git OID 和无源码 producer 标识。不得在报告、日志、check
摘要或审计事件中保留或转发 patch、源码 snapshot、prompt、模型响应、stdout/stderr、
SARIF/JUnit 原文、绝对路径、环境变量、身份凭据或任何 secret。

原始 evidence 和受控候选文件如确有后续人工审计需要，必须由独立的已批准保留政策
与 content-addressed 存储管理；本 handoff 不定义保存位置、访问控制或保留期限。该
政策缺失或无法证明时，输出最小化摘要并 `abstain`，而不是扩大日志或制品内容。

## Required production evidence

以下事项目前均为 `unverified`，缺失任一项时系统仅能保持本地 Shadow/`abstain`：

1. 独立 sandbox repository 的 identity、默认分支与真实事件测试；该子项已在
   `KeepJoyTod/web-ai-merge-sandbox` 的 `main`、workflow commit
   `27902f91fbbcb5441317066020cb42f2aa6ff75f` 和 PR #1 head
   `a16209199ca8256cbb47944366524ac72637b447` 上完成静态
   `pull_request_target` smoke；fork 事件与 artifact handoff 仍未验证；
2. 只读 GitHub App 的安装范围和最小权限实际验证；
3. producer 的 OIDC 或等效签名、验签密钥轮换和制品不可变存储；
4. Sandbox GitHub Actions workflow 在 fork 与同仓 PR 上的运行边界；
5. required check、Ruleset、Code Owner 和 merge queue 对最终 SHA 的复验；
6. 真实内部模型、隔离 runner 和 artifact store 的网络/身份/保留策略联调。

## Local verification scope

`verified`：本地 verifier 的报告契约与其定向测试已确认 reports 绑定 candidate、
evidence、intent、policy、B/L/R、producer、tree 和受控检查摘要；不一致输入
fail closed。详见 `ai-merge-verification-report-contract.md`。

`inference`：把相同绑定约束延伸到 GitHub Shadow handoff 可避免事件、artifact
和报告在跨阶段被替换，但实际 GitHub 身份和 workflow 语义仍需在 sandbox 验证。

`unknown`：sandbox 的准确仓库地址、App installation ID、OIDC issuer/audience、
签名格式、required check 名称和 merge queue 规则尚未提供，不能安全推断。
