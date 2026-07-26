# AI Merge Publisher 与治理预检加固计划（2026-07-25）

## 目标与边界

在现有 sandbox Draft PR #2 内修复 publisher 已复现的授权绑定与过期完成漏洞，并增加纯本地、
无网络的 GitHub 治理激活预检。所有输出继续 fail-closed；本阶段不获取凭据、不调用 GitHub API、
不创建 App/bot fork/Ruleset/secret/merge queue，不转换 Draft、不审批、不合并 `main`。

## Part 1：Publisher Core Hardening

- 范围：完整绑定 `CandidateWritePlan`、授权摘要、过期时间、发布 receipt 与 replay backend 接口。
- 负责人：Publisher Hardening Agent。
- 独占文件：`ai_merge_platform/github/publisher.py`、`ai_merge_platform/github/replay.py`、
  `tests/unit/test_github_publisher.py`、`tests/unit/test_github_replay.py`。
- 关键产物：覆盖全部安全字段的 canonical plan digest；publisher 对 OID/digest/branch/title/parent
  不变量的重验；finalize expiry 与 authorization digest 重算；published commit/branch/PR head/base
  receipt 绑定；可替换的 replay store Protocol。
- 依赖：现有 candidate writer 与 SQLite replay 行为；不实现网络 writer 或凭据适配器。
- 验证：新增 forged-plan、digest mutation、过期 finalize、forged authorization 和 receipt mismatch
  回归；运行 publisher/replay/candidate-writer 定向单测。
- 推荐模型：`Sol`，因为授权摘要、重放、过期和远端 receipt 属于高价值安全边界。

## Part 2：Governance Activation Preflight

- 范围：将治理模板和只读 GitHub inventory 投影为纯本地激活判定；静态 Shadow/Final-SHA 检查保持
  advisory，不能误列为生产 required gate。
- 负责人：Governance Preflight Agent。
- 独占文件：`ai_merge_platform/github/governance.py`、`tests/unit/test_github_governance.py`。
- 关键产物：对 repository/branch/workflow ID/check context/integration ID、PR 与 merge-group 覆盖、
  Code Owner 独立性、Ruleset/merge queue 能力、bypass/force/delete 和 owner approval 的 fail-closed
  预检；仅输出抽象、可审查的 change batch，不生成或提交 GitHub API payload。
- 依赖：当前 disabled governance template；真实 GitHub inventory 仍需合入 bootstrap 后只读采集。
- 验证：默认模板、缺失 workflow ID、advisory check、无独立 owner、无 merge-group 覆盖、bypass、
  feature unavailable 均 `abstain`；完整受信投影才 `ready-for-evaluate`。
- 推荐模型：`Terra`，因为边界已冻结，主体为规则化纯函数和单元测试。

## Part 3：共享契约、模板与知识库整合

- 范围：更新 publisher 安全契约、治理模板、架构/命令条目，明确 Final-SHA Static 只是 advisory，
  Required Gate 在真实 receipt/producer/final SHA 接线前保持 unresolved。
- 负责人：主 Agent。
- 独占文件：`docs/contracts/**`、`docs/ai-kb/**`、本计划、必要的共享测试与 `__init__.py`。
- 关键产物：默认 `required_checks=[]`、单独 `advisory_checks`、稳定 reason code/字段说明、外部
  bootstrap 与治理激活批准批次。
- 依赖：Part 1/2 接口完成；主 Agent 独立复核子 Agent 证据。
- 验证：JSON/YAML 解析、contract/static tests、`git diff --check`。
- 推荐模型：`Sol`，因为共享契约决定未来外部权限边界。

## Part 4：集成验证与 Draft PR 更新

- 范围：定向回归、Gitleaks、完整 `verify`、显式暂存、提交、普通 push 和远端 SHA/merge ref 核验。
- 负责人：主 Agent。
- 依赖：Part 1-3 完成；不得运行不可信外部 PR 代码。
- 验证：`py -3.12 -m unittest` 定向测试、`py -3.12 tools\test_runner.py verify`、Gitleaks、
  `git diff --cached --check`、`git ls-remote`。
- 推荐模型：`Terra` 执行常规集成，`Sol` 完成最终安全复审。

## Part 5：外部 Bootstrap 与治理批准（本阶段不执行）

- 范围：人工审阅 PR #2、转换 Draft、独立 review、精确 head 合入、无害后续 PR、只读冻结真实
  workflow/check/repository IDs；之后另批批准 bot fork/App/broker/Ruleset/merge queue。
- 依赖：Part 4 通过；必须存在独立第二名 Code Owner 或记录一次性 bootstrap 例外。
- 验证：默认分支 workflow、真实 check-run producer/head SHA、Ruleset evaluate 故障注入。
- 推荐模型：`Sol` 仅提供安全配置审查；真实批准和合入由人类 owner 完成。

## 已复现基线

当前实现的安全探针观察为：`FORGED_STATUS=ready`、`REQUEST_DIGEST_EQUAL=True`、
`POST_EXPIRY_FINALIZE_STATUS=success`。修复验收必须将这些路径分别变为稳定 `abstain`/`failure`，
并保持正常路径成功。

## 执行结果（2026-07-25）

- Part 1 已完成：`CandidateWritePlan` 的全部安全字段进入 canonical plan digest；授权时重新校验
  身份、策略、远端状态和计划，完成时重新计算 authorization digest 并拒绝过期、伪造授权或不匹配
  receipt。replay 层保留可替换 Protocol，SQLite 实现继续使用原子 reservation。
- Part 2 已完成：`governance.py` 仅消费受信的只读 inventory projection，缺少生产 gate、PR/
  `merge_group` 覆盖、独立 owner、Ruleset/queue 能力或任一安全条件时返回 `abstain`。即使返回
  `ready-for-evaluate`，输出也只是抽象 change batch，不是 GitHub API payload。
- Part 3 已完成：治理模板将当前 Shadow/Final-SHA Static checks 明确为 advisory，`required_checks=[]`；
  在真实生产 gate 固定 workflow/check/integration identity 并验证 exact-SHA receipt/report digest 前，
  不得把任何静态 workflow 作为生产 required gate。
- Part 4 已完成：主任务实际执行的定向回归为 `44/44 passed`；完整
  `py -3.12 tools\\test_runner.py verify` 退出码 `0`，其中 unit `145/145 passed`，总耗时
  `236.7s`。本文件后续仅为文档与知识库记录；提交前仍应重跑定向单测、`git diff --check` 和 staged
  Gitleaks。

## 未解决的外部风险

- `unverified`：真实 GitHub App、专用 bot fork、OIDC/JWKS broker、GitHub inventory 采集、Ruleset、
  Required Workflow、CODEOWNERS enforcement 与 merge queue 尚未配置或启用。
- `unverified`：真实生产 gate 尚未连接 receipt/report digest 和最终 merge-group SHA；当前静态
  workflow 只能提供 hygiene 证据。
- 外部设置写入前必须单独展示目标仓库、所需权限、精确配置、回滚方式和操作数量，并取得 owner 批准。
