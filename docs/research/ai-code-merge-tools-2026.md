# AI 代码合并／Git 冲突解决工具调研（2026-07-24）

## 结论

`verified`：截至本次访问，能从一手资料明确核验到“直接对 Git 文本冲突提出 AI 合并结果”的主流 IDE 产品是 **VS Code + GitHub Copilot**，且仍标为实验性、要求人工审阅后接受。

`verified`：没有发现可供横向比较的、由主流商用产品公开发布的“语义合并正确率”指标。因此不能把代码补全、PR 评审的准确率，或 Git 的“无文本冲突”当作 AI 合并正确率。

`verified`：可复现实验研究 **MergeBERT** 在其限定数据集上报告 **63--68%** 的 merge-resolution synthesis accuracy；这是研究模型/数据集的自动指标，不是 Copilot 或其他商用产品的 SLA，也不证明业务语义正确。

## 术语与口径

本文只把同时满足“读取当前／传入／共同祖先三方内容”和“生成候选冲突结果”的能力称为“AI 合并”。下列能力不等价：代码补全、提交信息生成、普通聊天问答、仅检测冲突、PR 代码评审、Git merge queue。

| 口径 | 可回答的问题 | 不能证明的内容 |
|---|---|---|
| 文本冲突已消除 | `<<<<<<<` 等标记已消失，Git 可继续操作 | 编译、测试、行为与双方意图正确 |
| 精确匹配（exact match） | 输出是否等于数据集保存的历史人工 resolution | 是否存在其他同样正确的 resolution；线上业务正确性 |
| 人工接受率 | 参与者是否愿意采纳建议 | 测试覆盖、长期缺陷率、跨仓库泛化 |

## 已核验的工具与证据

| 工具／定位 | 直接合并模型 | 公开指标及证据强度 | 主要限制与适用场景 |
|---|---|---|---|
| **VS Code + GitHub Copilot**（商用、IDE 内） | 在冲突文件点击 **Resolve Merge Conflict with AI**；官方说明会启动 agentic flow，分析两侧版本、merge base 和变更，给出候选，用户可接受或手工调整。 | `unknown`：官方文档未公布冲突解决正确率、接受率、数据集或可复现实验。此项不能填“准确率”。来源为 Microsoft 维护的 VS Code 文档，非厂商营销转述。 | 官方标注 **experimental**，需要 Copilot 订阅并要求 review。适合开发者本地逐文件处理、以测试门禁兜底；不适合无人审批的自动合并。[^vscode] |
| **MergeBERT**（研究原型，不应误报为当前主流 SaaS） | token-level 三方 diff + Transformer；把 resolution 生成改写为对从真实 merge commit 提取的 primitive pattern 做分类。 | `verified`，论文/预印本自报的自动评测：**63--68% accuracy**；作者还在 25 名 OSS 开发者、122 个真实冲突上做用户研究，但摘要没有给出可直接引用的接受率百分比。证据强度：同行评审论文的作者评测，**不是独立第三方基准，也不是商用工具指标**。 | 论文声明覆盖 Java、JavaScript、TypeScript、C#；年代与数据分布会影响外推。适合评估“AI 自动 resolution 仍不足以代替验证”的量级，而非直接采购。[^mergebert] |
| **通用代码 Agent：Claude Code、Cursor、Codex、JetBrains AI Assistant、GitLab Duo 等** | `unknown`：它们可以在用户把三方 diff/冲突文件和约束提供给 Agent 后生成候选编辑；但本次未核验到各产品一手资料中等价于上表“原生、直接 AI 冲突解决”的统一功能与公开正确率。 | `unknown`：不应以模型 coding benchmark、代码补全接受率或 PR-review 命中率替代合并正确率。 | 若采用，应把它们作为**候选生成器**，由 Git 三方视图、构建/测试和人工审批形成闭环；不要在 CI 中授予自动提交／自动合并权限。 |

## “正确率怎么样”：可执行判断

1. 对商用工具：当前公开、可核验的答案是 **unknown**，不是“接近 100%”。产品文档本身要求用户 review/accept，说明正确性责任仍在人和工程验证链路。
2. 对研究基线：63--68% 说明在受限任务上仍有约三分之一不能以该自动口径命中；而精确匹配还会低估“不同但正确”的答案、也会完全漏掉“文本正确但语义错误”。因此它只能用于风险定标。
3. `inference`：对 Java 服务端仓库，提升正确率的最大杠杆通常不是更换聊天模型，而是给模型固定 `base/left/right`、作者意图和可运行验证，再将结果限制为候选补丁。

## 推荐落地方式（先提高正确性，再追求自动化）

1. **低风险试点**：在 VS Code 的实验性 AI resolve 中，仅处理少量、测试容易覆盖的冲突；每次先保留原始冲突，审阅三方 diff，再运行模块级构建与相关测试。
2. **证据包输入**：固定三个完整 commit OID 和唯一 merge base；把双方必须保留／必须改变的行为、未知项和验收测试一并交给 AI。项目现有 `ai_merge_bundle` 流程明确：clean preflight 不代表语义正确。[^bundle]
3. **硬门禁**：AI 只能生成 patch；必须通过编译、单测、集成/契约测试、静态检查，并由了解两侧业务的人审批。对认证、支付、并发、数据迁移、权限改动，默认人工处理或双人审阅。
4. **用自己的仓库测“接受率”**：抽取 30--50 个历史真实冲突，隐藏当年人工 resolution；让工具生成候选，记录 (a) 可应用率、(b) 编译率、(c) 测试通过率、(d) 两位审阅者接受率、(e) 返工/回滚数。按语言、冲突规模、目录分层报告；不要只报“Git clean”。

## 来源（本轮已访问）

[^vscode]: Microsoft, *Resolve merge conflicts in VS Code*，官方文档源文件，说明 AI resolve 为 experimental、需要 Copilot 订阅、使用 merge base、并要求 review/accept。<https://raw.githubusercontent.com/microsoft/vscode-docs/main/docs/sourcecontrol/merge-conflicts.md>（访问：2026-07-24）

[^mergebert]: Svyatkovskiy et al., *Program Merge Conflict Resolution via Neural Transformers*，ESEC/FSE 2022 版本的 arXiv 页面；摘要给出 63--68% accuracy、语言范围及 25 名开发者/122 个冲突的用户研究规模。<https://arxiv.org/abs/2109.00084>（访问：2026-07-24）；DOI：<https://doi.org/10.1145/3540250.3549163>。

[^bundle]: 本仓库已读取的 AI 合并证据包说明：<../ai-merge-bundle.md>（本轮读取：2026-07-24）。它是本地流程资料，不是外部产品评测。

## 未解决风险

- `unknown`：当前没有找到由独立第三方对 Copilot、Claude Code、Cursor、JetBrains AI Assistant、GitLab Duo 在同一真实合并冲突数据集上的公开、可复现实验；因此无法负责任地给出“主流工具准确率排行榜”。
- `unverified`：具体产品在不同订阅、IDE 版本、组织策略和模型版本下的可用性会变化；采购前应在目标 IDE/企业租户复核功能开关、代码数据边界与审计能力。
- `inference`：若目标是生产合并正确性，优先投资“受控输入 + 分层测试 + 人工审批 + 自有历史冲突回放”比追求单一百分比更可靠。
