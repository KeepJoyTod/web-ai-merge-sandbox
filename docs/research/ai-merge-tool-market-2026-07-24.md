# AI 代码合并工具市场核查

核对日期：2026-07-24
范围：Git 三方合并中的冲突分析、候选修复或自动提交；不把普通补全、代码审查或 Merge Queue 误计为“AI 自动合并”。

## 结论

`verified`：在本轮能直接核对的主流平台官方资料中，GitLab Duo 是唯一明确说明可自动分析 MR 冲突、修改冲突文件、创建 commit 并推送回源分支的产品；该能力仍为 Beta。

`verified`：没有找到任何上述商业产品公开的、可复现且可横向比较的“生产语义正确率”或“90%+ 合并正确率”。因此不能把营销案例、代码评审命中率、Git clean、构建通过率或通用 coding-agent 基准换算为 AI merge 正确率。

## 产品能力与公开正确率

| 类别 / 产品 | 本轮可核实能力 | 是否是原生 AI 冲突解决 | 公开正确率 |
|---|---|---:|---|
| GitLab Duo Agent Platform | 可分析 merge conflict、编辑冲突文件、创建 commit、推送到 MR source branch；受分支保护和权限约束。Beta。 | 是 | `unknown`：官方页面没有数据集、样本量、构建/测试、人工语义验收或生产回归率。 |
| GitHub Copilot | 官方资料可核实 Cloud Agent、代码修改与 review；GitHub 的冲突解决文档仍以 conflict editor / 命令行为主。本轮未核实到它提供等价的原生三方自动冲突提交能力。 | 未核实 | `unknown` |
| Cursor | Agent 可编辑代码并运行终端；Merge Queue 用于管理合并栈。本轮未核实到官方承诺 AI 三方冲突语义选择或自动 resolution commit。 | 未核实 | `unknown` |
| Claude Code | 可读取/编辑仓库、运行命令、创建 PR，因而能被工作流编排来处理冲突；本轮未核实到专用三方合并产品能力。 | 否（通用 Agent） | `unknown` |
| OpenAI Codex | 通用 coding agent，可编排 Git 与 patch；本轮可读取的 OpenAI 官方公开 README / docs 未声明专用三方冲突候选或合并门禁能力。 | 否（通用 Agent） | `unknown` |
| Bitbucket / Atlassian Intelligence | Bitbucket Cloud 官方冲突流程要求本地拉取、人工编辑、提交和推送；本轮未核实到 AI 自动解冲突路径。 | 否 / 未核实 | `unknown` |
| Windsurf | 当前官方资料的产品路径与归属未能可靠核验，不能据历史社区教程认定有此能力。 | `unknown` | `unknown` |

## 可复现实验数字：只能作为技术基准，不是商业产品成绩

- `verified`：MergeBERT 论文在其数据集与自动指标下报告 merge-resolution synthesis **63%–68% accuracy**；该论文还做了 25 名 OSS 开发者、122 个真实冲突的用户研究。它不是当前商业产品的生产正确率，也不等于行为正确性。
- `verified`：DeepMerge 在 8,719 个 JavaScript 非平凡 resolution 的 held-out test set 上报告约 **37%** 的正确预测；短于等于 3 行的子集报告 **78%**。这个选择性子集不应被拿来代表全量冲突或生产准确率。

## 正确率阅读规则

1. 文本 match / patch applicability：候选是否接近历史提交；不证明开发者历史答案无误。
2. parse / build / test pass：分别只是语法、依赖或有限行为证据。
3. 生产语义正确率：需要固定 `base / left / right`、独立 oracle、真实 CI、人工验收及合并后的回归窗口；商业产品本轮均无公开可比数据。
4. 对生产使用，应报告 `auto-accept precision`、严重度加权错误接受率、覆盖率和 abstain 率，而不是单一“解决率”。

## 开源选项

| 工具 | 开源状态与定位 | 适用范围 | 正确率 / 建议 |
|---|---|---|---|
| [Mergiraf](https://codeberg.org/mergiraf/mergiraf) | GPL-3.0；syntax-aware Git merge driver，不是 AI。 | 多语言源码与部分声明式格式；仅在明确可交换的语法位置自动合并，顺序敏感位置保留冲突。 | 无可比“正确率”披露；优先作为 `git ort` 后的结构化候选层。 |
| [IntelliMerge](https://github.com/Symbolk/IntelliMerge) | MIT；图模型、refactoring-aware 的 Java 三方合并研究工具，不是 LLM；公开版自 2020 年起不再更新。 | Java。 | 论文在 10 个项目、1,070 场景报告 auto-merge precision 88.48%、recall 90.22%；不是总体/生产正确率。适合离线回放评估。 |
| Git `ort` / `merge-tree` | Git 自带开源三方合并基线，不是 AI。 | 通用 Git 仓库。 | 提供确定性文本/重命名合并与预演；`clean` 不等于语义正确。 |
| [MergeFix](https://github.com/faw21/mergefix) | MIT；可调用 Claude、OpenAI 或本地 Ollama 的开源 CLI。 | 逐文件预览与人工确认 apply，也可 CI 自动 apply。 | 2026-03 有更新，但没有公开可复现的合并正确率；只能作为 proposal 层。 |
| [Merge-Bench](https://github.com/benedikt-schesch/Merge-Bench) | MIT；基准，不是合并器。 | 真实冲突评测。 | README 的最佳模型为 47.1% developer-equivalent、52.6% code-normalized equivalent；不可改称生产语义正确率。 |
| MergeBERT / DeepMerge | 有论文与实验，但本轮未核实到可作为当前生产组件的官方、受维护开源发行物。 | MergeBERT：Java、JavaScript、TypeScript、C#；DeepMerge：研究中的 JavaScript 数据集。 | 仅可使用论文的实验数字；不应把它们称为开箱即用的生产工具。 |

`verified`：Mergiraf 官方文档说明它在顺序无关的语法位置自动解决冲突，在顺序有意义的位置保留给人工决定；IntelliMerge 官方仓库将其定义为 Java 的 graph-based、refactoring-aware 三方合并工具，并标注 MIT 许可。

`inference`：若目标是生产 AI Merge，首选组合不是“找一个开源 LLM merge bot”，而是 `Git ort/merge-tree -> Mergiraf（命中语言时）-> 内部模型候选/abstain -> 隔离验证`。这样可保留确定性基线、控制模型的写入范围，并对模型无法可靠解决的冲突明确弃权。

## 对本项目的选择

`inference`：GitLab Duo 可作为一个候选生成器试点；Copilot、Cursor、Claude Code、Codex 可作为可替换的 proposal 层。无论使用哪一个，生产闭环仍应固定：

```text
Git ort / merge-tree -> AST 或规则合并 -> AI candidate 或 abstain
-> 隔离 build + test + security + contract -> Code Owner
-> merge queue 最终 SHA 重验
```

任何候选缺少精确三方输入、验证失败/超时、输出越界或无法解释时，应回退人工；不应由模型自评通过。

## 企业常用的合并组合

`verified`：GitHub、GitLab、Azure DevOps 的官方能力都把企业合并治理建立在 PR/MR、审批、必需检查以及队列/集成验证上，而不是依靠 AI 自动选择冲突答案。

| 企业常见组合 | 平台能力 | 适用情形 |
|---|---|---|
| GitHub Enterprise + Actions + Rulesets/Branch Protection + CODEOWNERS + Merge Queue | required checks、Code Owner approval、队列 `merge_group` 上的最终 CI。 | GitHub 为中心、并发合入较高的团队。 |
| GitLab + CI/CD + Approval Rules/Code Owners + Merged Results / Merge Trains | approval rules、Code Owners，合并队列中的组合 pipeline。 | 自托管或 GitLab 为中心的团队。 |
| Azure DevOps Repos + Pipelines + Branch Policies | 最少 reviewer、build validation、status checks 等阻塞策略。 | Microsoft/.NET/Azure DevOps 为中心的团队。 |
| Bitbucket + Pipelines + merge checks | `unverified`：通常按 PR 和检查治理，但本轮官方页面无法获得有效正文，具体能力需按 Cloud/Data Center 与订阅核验。 | Atlassian 为中心的团队。 |

`inference`：实际生产流水线一般是：开发者或 Git `ort` 先完成无歧义合并；有冲突则人工处理，或让受控 Agent 在候选分支提出 patch；再以 CI、安全扫描、契约/迁移检查和 Code Owner 审批决定是否合入。高并发项目将上述检查放到 merge queue/train 的最终临时 SHA 上重新跑。

企业应采购/建设的是这条控制链，而不是单一“AI merge 工具”。AI 的合理位置是 PR review、冲突风险解释、候选 patch、测试补充和知识检索；平台的审批、权限、必需检查、审计和队列终检仍是最终裁决。

## 一手来源

- GitLab Docs, [Resolve conflicts with GitLab Duo](https://docs.gitlab.com/user/project/merge_requests/conflicts/#resolve-conflicts-with-gitlab-duo)
- GitHub Docs, [Resolve merge conflicts on GitHub](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/resolving-a-merge-conflict-on-github)
- GitHub Docs, [About Copilot cloud agent](https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent)
- GitHub Docs, [Managing a merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue) and [Code Owners](https://docs.github.com/en/enterprise-cloud@latest/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)
- GitLab Docs, [Merge request approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/) and [Merge trains](https://docs.gitlab.com/ci/pipelines/merge_trains/)
- Microsoft Learn, [Azure Repos branch policies](https://learn.microsoft.com/en-us/azure/devops/repos/git/branch-policies?view=azure-devops)
- Mergiraf, [official Codeberg repository](https://codeberg.org/mergiraf/mergiraf) and [conflict limitations](https://www.mergiraf.org/conflicts.html)
- Symbolk, [IntelliMerge repository](https://github.com/Symbolk/IntelliMerge)
- Yuan et al., [IntelliMerge paper metadata](https://doi.org/10.1145/3360596)
- faw21, [MergeFix repository](https://github.com/faw21/mergefix)
- Schesch et al., [Merge-Bench repository](https://github.com/benedikt-schesch/Merge-Bench)
- Cursor Docs, [Agent overview](https://cursor.com/docs/agent/overview) and [Merge Queue](https://cursor.com/docs/cursor-review/merge-queue)
- Anthropic Docs, [Claude Code GitHub Actions](https://code.claude.com/docs/en/github-actions)
- OpenAI Codex, [official repository README](https://github.com/openai/codex/blob/0dfa778dae6a94b2ff2c69176cbaf063a3bf18a1/README.md)
- Atlassian Support, [Resolve merge conflicts](https://support.atlassian.com/bitbucket-cloud/docs/resolve-merge-conflicts/)
- Svyatkovskiy et al., [MergeBERT](https://arxiv.org/abs/2109.00084)
- Dinella et al., [DeepMerge](https://arxiv.org/abs/2105.07569)

## 未解决项

- 各工具在私有代码、目标语言、长上下文、跨文件重构和高风险目录上的表现：`unknown`。
- GitLab Duo Beta 在目标仓库上的真正自动接受精度和回归率：`unknown`，必须先以历史回放和 Shadow 模式测量。
