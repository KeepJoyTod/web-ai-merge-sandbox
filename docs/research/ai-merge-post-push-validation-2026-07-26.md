# AI Merge PR #2 推送后验证报告（2026-07-26）

## Metadata

- scope: `project`
- status: `verified`（本地验证与可读的 GitHub API 字段）；外部治理配置状态另有标注
- tags: `ai-merge`, `github`, `pull-request`, `shadow-check`, `governance`, `risk`
- keywords: `PR #2`, `e43dbb8`, `Final SHA`, `Ruleset`, `Draft`, `Shadow static evidence validation`
- source_paths: `ai_merge_platform/github/governance.py`; `.github/workflows/ai-merge-final-sha.yml`; `docs/contracts/ai-merge-github-governance.template.json`
- evidence: 本地 Git、完整验证命令和 GitHub REST 只读查询，执行日期为 2026-07-26
- verification: 本文“验证证据”中的命令和已观察结果
- expires_when: PR head、默认分支 workflow、GitHub Check、仓库权限或治理配置变更时

## 结论

Draft PR #2 的最终代码提交 `e43dbb89939047525878ce03afa80dba9873921c` 已推送且可无 Git 冲突合并；该 SHA 的 `AI Merge Shadow Static` workflow 与 `Shadow static evidence validation` check 都已成功。

仓库内的 publisher 与治理预检加固已经本地验证，但正式治理门禁尚未启用：Final-SHA workflow 仍未进入默认分支；虽然当前 GitHub CLI 凭据是管理员且有 `repo` scope，私有仓库所在 GitHub 计划仍不支持读取或配置 `main` 保护与 Ruleset。因而不得把本次成功的静态 Shadow check 解释为 Required Workflow、Code Owner enforcement 或 merge queue 已生效。

![GitHub API 证据快照（非浏览器截图）](assets/ai-merge-post-push-api-evidence-2026-07-26.svg)

> 截图说明：上图是由本轮 GitHub API 的已验证字段渲染的证据快照，不是浏览器页面截图，也不替代 GitHub UI 复核。

## 验证证据

| 项目 | 已观察结果 | 状态 |
| --- | --- | --- |
| PR | `#2`、`open`、`draft=true`、`mergeable=true`、`mergeable_state=clean` | `verified` |
| PR base/head | `main@27902f91fbbcb5441317066020cb42f2aa6ff75f` → `chore/codex-ai-merge-platform-bootstrap-20260725@e43dbb89939047525878ce03afa80dba9873921c` | `verified` |
| 远端引用 | `refs/pull/2/head` 与 head 分支均为 `e43dbb8…`；`main` 仍为 `27902f9…` | `verified` |
| GitHub Check | `Shadow static evidence validation`，`completed/success`，head 为 `e43dbb8…` | `verified` |
| GitHub Actions | `AI Merge Shadow Static`，event=`pull_request_target`，run=`30187144777`，`completed/success` | `verified` |
| 本地完整验证 | `python tools/test_runner.py verify` 退出码 `0`，耗时 `212.9s`；unit `145/145`、integration `47/47` | `verified` |
| 暂存安全检查 | `git diff --cached --check` 通过；staged Gitleaks 未发现泄露 | `verified` |

只读 GitHub API 查询使用本机 Git 凭据管理器提供的凭据；凭据未输出、未写入文件或报告。

## 风险处置状态

| 风险 | 当前证据 | 处置状态 |
| --- | --- | --- |
| Final-SHA 仍是 advisory | `.github/workflows/ai-merge-final-sha.yml` 存在于 PR head，但本轮 `git cat-file -e sandbox/main:...` 确认它不在默认分支；最终 SHA 仅有 Shadow check | `verified`，尚不能启用 required gate |
| Ruleset 与 `main` 保护不可用 | 管理员身份、`repo` scope 下，两个 API 均返回 HTTP `403`，并明确要求升级到 GitHub Pro 或将仓库公开 | `verified` 为 GitHub 计划能力限制；实际配置 `unknown` |
| Code Owner 独立性不足 | PR 中 `CODEOWNERS` 的所有规则均指向 `@KeepJoyTod`；该文件本身注明 enforcement 依赖 Ruleset | `verified`，需在外部 bootstrap 前落实独立审批人或记录一次性例外 |
| OIDC/JWKS、GitHub App、bot fork、merge queue | 本轮未配置、未调用相关 API 或写入设置 | `unverified` / 未启用 |

## 下一步与批准边界

本轮外部治理写入次数：`0`。未转换 Draft、未合并 PR、未修改 `main`、未创建 App/secret/Ruleset/merge queue。

在 GitHub 计划能力可用前，不应尝试治理写入。后续需要由 owner 在以下互斥路径中作出产品/成本决策：升级该私有 sandbox 所在计划以支持 branch protection/Rulesets，或评估公开仓库是否符合数据与安全边界。两条路径均不在本轮授权内，且不能以降低私有性为默认替代方案。

计划能力可用后，如要进行治理写入，必须另行展示并批准：

1. 目标：`KeepJoyTod/web-ai-merge-sandbox` 的 `main`。
2. 所需权限：仓库 Administration（读取 inventory；写入时才需治理修改权限）。
3. 精确配置：基于已读取的 inventory 生成，当前不臆造 Required Workflow/check 名称或 Ruleset payload。
4. 操作数量与回滚：逐项列出，默认每项可独立回滚。

这保持当前 fail-closed 顺序：先将 Final-SHA workflow 人工审阅并合入默认分支，再通过无害后续 PR 读取其真实 check producer/head SHA，最后才评估或启用 required workflow、独立 owner enforcement 与 merge queue。
