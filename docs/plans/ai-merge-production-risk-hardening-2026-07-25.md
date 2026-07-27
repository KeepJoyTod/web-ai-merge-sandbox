# AI Merge 生产风险加固计划（2026-07-25）

## 目标与边界

在私有 sandbox 的现有 Draft PR 上继续落地生产前控制：最终 SHA 绑定、人工审批契约、publisher 最小权限边界、防重放和 GitHub 治理配置草案。AI、模型和候选 writer 仍不得审批、合并、写上游默认分支或绕过 Ruleset。

本轮允许修改当前 PR 分支并运行本地测试；不创建 GitHub App、bot fork、secret、Ruleset 或 merge queue，不修改 `main`，不写 `KeepJoyTod/web`。任何真实权限或仓库设置变更必须在展示目标、权限、配置和数量后另行获得批准。

## Part 0：威胁模型与共享契约

- 范围：dispatch / OIDC attestation、publisher、replay store、PR head、merge-group head、Code Owner 与 Ruleset 的信任边界。
- 负责人：主 Agent；Security Review Agent 只读审查。
- 允许修改：主 Agent独占本计划、`docs/contracts/**`、`docs/ai-kb/**`；审查 Agent 不修改文件。
- 关键产物：STRIDE/abuse-case 结论、稳定输入输出契约、外部写入 hard-stop 清单。
- 依赖：现有 candidate writer、Shadow handoff 和 verification report 契约。
- 验证：静态读取、目标单元测试和最终集成审查。
- 推荐模型：`Sol`，因为涉及跨信任边界、安全授权和最终架构决策。

## Part 1：Final-SHA 与人工门禁

- 范围：PR / `merge_group` 精确 SHA 归一化、stale/failure 判定、CODEOWNERS 和安全 Actions workflow。
- 负责人：Final SHA Gate Agent。
- 独占文件：`ai_merge_platform/github/final_sha.py`、`tests/unit/test_github_final_sha.py`、`.github/workflows/ai-merge-final-sha.yml`、`.github/CODEOWNERS`。
- 预期产物：纯函数 final-SHA gate；`pull_request_target`/`merge_group` fail-closed workflow；`@KeepJoyTod` bootstrap ownership。
- 依赖：不调用 publisher，不读取 secret，不执行 PR worktree。
- 验收命令：`py -3.12 -m unittest tests.unit.test_github_final_sha -v`；YAML/权限静态检查。
- 回传格式：读取证据、修改文件、命令与观察结果、剩余风险、事实标注。
- 推荐模型：`Terra`，因为边界已明确，主体是常规门禁实现与测试。

## Part 2：Publisher 与耐久防重放核心

- 范围：受信 dispatch 时效/identity/allowlist、一次性 request reservation、远端状态重验、只生成 draft bot-fork 写操作的适配器边界。
- 负责人：Publisher Replay Agent。
- 独占文件：`ai_merge_platform/github/replay.py`、`ai_merge_platform/github/publisher.py`、`tests/unit/test_github_replay.py`、`tests/unit/test_github_publisher.py`。
- 预期产物：标准库实现的 SQLite 原子 replay store 与纯 publisher service；不实现凭据获取和真实网络写入。
- 依赖：复用 `candidate_writer.py` 的 ready plan，不修改其现有契约。
- 验收命令：`py -3.12 -m unittest tests.unit.test_github_replay tests.unit.test_github_publisher -v`。
- 回传格式：读取证据、修改文件、命令与观察结果、剩余风险、事实标注。
- 推荐模型：`Sol`，因为并发重放、原子性和权限边界属于高价值安全实现。

## Part 3：OIDC / GitHub App / Ruleset 部署契约

- 范围：受信身份 attestation 输入、最小 GitHub App 权限、bot fork 限定、required workflow/check、Code Owner、merge queue 和 bypass 禁止项。
- 负责人：主 Agent。
- 允许修改：`docs/contracts/**`、必要的 contract tests；不创建真实 App、secret、fork 或规则。
- 预期产物：机器可审查的治理配置模板与部署前检查清单；将未知身份和 repository ID 保持为占位符并 fail-closed。
- 依赖：Part 1/2 接口稳定；实际外部 ID 仍需 owner 提供或授权只读查询。
- 验证：contract tests、schema/static checks；真实 GitHub 设置标记 `unverified`。
- 推荐模型：`Sol`，因为错误权限会直接扩大外部写入能力。

## Part 4：集成验证与 Draft PR 更新

- 范围：整合独占文件、回归、Gitleaks、完整 `verify`、差异审查、提交和当前 PR 分支非 force push。
- 负责人：主 Agent；Security Review Agent 在整合后复审。
- 产物：可审查提交、精确 head SHA、GitHub Shadow 结果和未授权外部变更清单。
- 依赖：Part 1–3 完成；子 Agent 结论须由主 Agent 独立复核。
- 验证：目标单测、`git diff --check`、Gitleaks staged/full-history、`py -3.12 tools\test_runner.py verify`、远端 ref/PR head 核验。
- 推荐模型：`Terra` 执行常规集成，`Sol` 完成最终安全把关。

## 文件所有权与协作审计

- 主 Agent 独占共享契约、计划、知识库、Git index/commit/push 和最终验证。
- Final SHA Gate Agent 与 Publisher Replay Agent 的修改范围互不重叠；不得修改共享 `__init__.py`、现有 contract 或 runner。
- Security Review Agent 只读，不修改任何文件。
- 如接口决策变化或出现文件重叠，受影响 Agent 必须暂停，由主 Agent协调后再继续。

## 执行结果

- 协作降级：Final SHA Gate、Publisher Replay 和 Security Review 三个 Agent 均因外部服务余额不足返回 `403`，未读取回传证据、未修改文件。主 Agent 按已登记独占范围顺序完成全部实现与复审；不得声称并行加速。
- Part 0：已形成 publisher security contract，明确 OIDC projection 不是密码学证明、禁止自制 JWT 验签、App/bot fork 最小权限、replay crash 后人工对账和 required workflow hard-stop。
- Part 1：已实现 PR/merge-group final-SHA 纯 gate、只读静态 workflow 与 `@KeepJoyTod` CODEOWNERS bootstrap。workflow YAML 已解析；目标测试与全量回归通过。它在合入默认分支并被 Required Workflow Ruleset 固定前仍为 advisory。
- Part 2：已实现 SQLite `BEGIN IMMEDIATE` 原子 reservation、collision/replay/expiry/terminal state，以及 publisher 对 identity/policy/time/remote snapshot/draft receipt 的 fail-closed 绑定。并发测试证明同一数据库文件 8 个请求仅 1 个 reservation 成功；真实多副本需共享高可用存储。
- Part 3：已增加 disabled governance template，默认 merge queue 关闭、workflow ID 为空、bypass 为空、force/delete 禁止、外部 identity/installation 保持 unresolved。模板不是 GitHub API payload，未调用任何设置 API。
- Part 4：定向测试 18/18、相关安全回归 34/34、unit 127/127、bundle 18/18、integration 47/47；完整 `verify` 含 Gitleaks 全历史扫描退出 0，总耗时 335.2 秒。主实现提交 `6d1a52d0b11baa912c8083e228844dc34b0f7419` 已非 force push 到现有 Draft PR #2；GitHub 页面确认 base=`main`、head 分支未变、无冲突，并确认 `AI Merge Shadow Static / Shadow static evidence validation` 在 run `30158786031` 中成功。记录本证据的文档提交会再次推进 PR head，最终精确 SHA 与其 Shadow 结果必须在 push 后外部核验。

阶段状态：仓库内实现与本地验证为 `verified`；真实 OIDC 验签/broker、GitHub App、bot fork 写入、Ruleset、Code Owner enforcement 和 merge queue 均为 `unverified`，且未获本轮外部设置写入授权。
