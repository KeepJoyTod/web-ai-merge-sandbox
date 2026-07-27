# AI Merge Verification Report Contract

## Status

`partially verified locally`（2026-07-25）。本契约定义 verifier 到后续审批
gate 的纯数据交接；不代表 Kubernetes runner、报告签名、对象存储、GitHub
required check 或 merge queue 已部署。

## Purpose and boundary

`ai_merge_platform.verify.report.build_verification_report` 只接受可信适配层
生成的受限数据，输出冻结的 `VerificationReport` 和 canonical SHA-256 digest。
报告不携带 patch、prompt、模型响应、stdout/stderr、绝对路径、环境变量、token，
或 JUnit/SARIF 原文。

报告不是授权合并的信号。AI 仍只能提出 candidate 或 `abstain`；后续 gate 必须
验证可信发布者、Code Owner 审批和 merge queue 的最终 SHA。

## Required bindings

每份报告都绑定以下不可缺少的值：

1. `repository_identity`、candidate 的精确 `base`/`left`/`right` commit/tree；
2. canonical `candidate_digest`、candidate patch SHA-256、claimed 与 observed
   result tree；
3. evidence manifest、intent、policy digest；当前 artifact digest 必须与
   candidate 的 evidence manifest digest 相同；
4. runner profile digest、可信 producer、排序后的工具版本；
5. policy-required check 的完整有序 receipt 集，以及所需 JUnit/SARIF 摘要。

candidate 的 `left.tree` 必须等于 `VerificationContext.left_tree`，其 preimage
tree 也必须等于 left tree。verification producer、claimed tree 与 candidate 的
对应值必须完全相同；observed tree 必须是有效 Git OID。

## Success rules

仅当以下条件同时成立，报告才可为 `success`：

1. verifier 已明确 `success`，且无 reason code；claimed result tree 存在并等于
   observed result tree；
2. 每个 required check 以及其 receipt 恰好出现一次且为明确 `success`；缺失、
   重复、跳过、超时、非零退出、输出限制或未知状态都失败；
3. 所需 artifact kinds 完整、唯一并 canonical 排序；SARIF `high`/`critical`，
   或 JUnit failures/errors/skipped 非零，均强制 failure；
4. 隔离 worktree 在检查完成后重算 tree；任何 tracked 或 untracked 文件变化使
   post-check tree 与 patch 后 observed tree 不同，返回
   `POST_CHECK_TREE_MISMATCH`。

失败报告使用受控大写 reason code；原始异常和工具输出不得透传。输入 schema 或
绑定本身无效时，构造器拒绝生成报告，调用方必须 fail closed。

## Canonicalization and retention

工具版本、artifact kinds 和 artifact summaries 都按稳定顺序 canonicalize，确保
相同可信输入得到同一 report digest。receipt 顺序必须与 policy-required checks
相同，不能由调用方重排。

`frozen dataclass` 和 digest 不等于生产级不可变存储。可信发布者签名、write-once
content-addressed 存储、runner receipt/image/command-policy 绑定及审批 gate 的
复验仍是后续实现项；缺失任一项时不得作为生产 merge gate 成功证据。

## Local verification

```powershell
D:\python\python3.12.9\python.exe -m unittest tests.unit.test_verify_command tests.unit.test_verify_worktree_environment tests.integration.test_verify_worktree tests.integration.test_verify_isolated_service tests.unit.test_runner_profile tests.unit.test_verify_report -v
```

本轮结果：31/31 通过。该命令创建本地临时 Git worktree；未连接 GitHub、Kubernetes
或目标仓库的真实 CI。
