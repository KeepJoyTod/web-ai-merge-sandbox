# 用 AI 提高代码合并正确性：证据、架构与评估方案

日期：2026-07-23
研究范围：代码冲突解决、跨分支变更整合、合并前审查与合并门禁
证据口径：优先论文原文、作者项目文档和平台官方文档；2026 年 arXiv 论文均按预印本处理。

## 证据标签

- `verified`：本轮已直接读取相应一手来源，陈述不超出来源支持范围。
- `inference`：基于已核验事实形成的工程设计或阈值建议，不是来源原文结论。
- `unverified`：本轮没有直接验证，不能作为上线依据。
- `unknown`：缺少组织、仓库或运行环境数据，当前不能安全判断。

## 执行摘要

**结论：AI 最适合成为“候选生成器、上下文检索器和风险提示器”，不适合单独成为合并正确性的裁决者。** 推荐系统应固定真实三方输入，在隔离环境中生成候选，交由独立、确定性的验证器和新鲜人工批准裁决；任何失败、歧义、陈旧证据或身份不匹配都应 `fail-closed` 回到人工处理。`inference`

关键依据如下：

1. Git 的默认 `ort` 是三方合并；即使没有文本冲突，仍可能产生反直觉结果。Git 明确说明，当一侧后来撤销共同变更时，合并只看两个 heads 与 merge base，撤销过的变更仍可能出现在结果中；`git merge-tree` 还明确警告，修改/删除、二进制、文件/目录、重命名等冲突并不都能由冲突标记表示。[1][2][3] `verified`
2. 结构化合并能减少行级误冲突，但不消除语义风险。Spork 在 119 个开源项目的 1,740 次真实 Java 文件合并上展示了格式保留和耗时方面的改进，同时论文也把格式改变和极端运行时间列为既有结构化方法的重要边界。[6] Mergiraf 明确保留顺序敏感语句的冲突，并承认“Java 成员顺序无关”是一个在反射场景下可能失效的假设；它还展示了 Git 可静默生成重复 JSON key 的案例。[7] `verified`
3. 语义验证比“无语法冲突”更接近目标。SafeMerge 将目标定义为 `semantic conflict freedom`，即合并程序不引入新的不期望行为，并在 52 个真实合并场景上评估；这说明语义性质可以被部分验证，但不能据此推断其适用于所有语言、依赖和仓库。[5] `verified`
4. 当前 LLM 证据不足以支持无监督自动合并。Merge-Bench 的 2026 年预印本包含 1,439 个仓库、11 种语言、7,938 个真实冲突 hunk；最佳商业模型跨语言的归一化源码等价率为 52.6%，Java 单项为 62.5%。论文明确说明该指标只是正确性的代理，开发者提交的 ground truth 也可能错误；当错误解决的代价设为正确收益的两倍时，所评模型全部为负收益。[10][11] `verified（预印本）`
5. 上下文选择比盲目扩大窗口更重要。Rover 的 2026 年预印本使用依赖图上下文，在 8,284 个 merge pairs 上优于邻近行上下文；但主指标仍是字符串相似度，未运行单测，作者也明确指出字符串指标不能完整反映功能，并列出异常处理、语言特性和 inline assembly 等边界。[12][13] `verified（预印本）`
6. 平台门禁存在容易被误读的语义。GitHub 官方文档说明 required check 的 `successful`、`skipped` 或 `neutral` 均可能满足保护规则，管理员默认可能绕过；合并队列会创建不同于 PR head 的临时 SHA，并要求针对 `merge_group` 重跑检查。[15][16] 因此，AI 系统必须验证“可信发布者对精确最终 SHA 给出显式成功”，不能只读取平台上的绿色外观。`verified` + `inference`

## 一、“正确性”的分层定义

正确性不是一个布尔标签，也不能由模型置信度、无冲突标记、能编译或测试通过中的任何一个单独证明。建议把它建模为分层证据；越往下越接近业务目标，但安全是贯穿各层的独立约束。`inference`

| 层级 | 可验证问题 | 可接受证据 | 不能证明什么 |
|---|---|---|---|
| 文本正确性 | 是否保留两侧应保留的改动；是否有冲突标记、截断、重复键、误删 | 三方 diff、tree OID、结构化差异、人工标注 | 无标记不代表无冲突；与开发者历史解决文本相同也不保证开发者当时正确。[3][7][11] `verified` |
| 语法/结构正确性 | 结果能否被目标语言解析；AST 是否满足结构约束 | parser、formatter check、schema validator | 语法合法不代表可链接、可运行或行为正确。Rover 的人工抽样中，高字符串相似度组仍有语法失败。[13] `verified（预印本）` |
| 构建正确性 | 完整依赖图下能否编译、链接、生成制品 | 可复现 build、锁文件校验、依赖解析 | 构建成功不代表测试覆盖到跨分支交互，也不代表无漏洞。`inference` |
| 测试正确性 | 双方既有测试、合并新增测试和跨变更测试是否通过 | 单元、集成、契约、端到端、属性测试；覆盖率与变异测试作辅助 | 测试只证明有限输入和断言；弱断言、缺覆盖、flaky 或 reward hacking 会给出假阳性。[11] `verified` |
| 行为正确性 | 对规定输入域，合并后行为是否保持双方应保持的性质且实现新组合语义 | 可执行规范、差分/属性验证、不变量、生产影子流量 | 有限测试不能证明一般等价；程序等价通常不可判定，完整验证在真实软件上不可扩展。[5][11] `verified` |
| 意图正确性 | 结果是否符合两侧作者、产品和接口契约的真实意图 | 可追溯需求/ADR、验收标准、双方 owner 审批、冲突解释 | 代码和历史提交无法唯一恢复未写下的意图；模型“解释得通”不是证据。`inference` |
| 安全正确性 | 是否新增漏洞、泄露、越权、供应链或策略绕过 | CodeQL/SAST、secret/dependency/IaC 扫描、权限差异、威胁模型、安全 owner 审批 | 扫描无告警不代表无漏洞；GitHub 官方也承认 AI 可能给出不安全代码，要求人工审查和测试。[17][18] `verified` |

### 必要前置条件：输入与证据身份

在上述分层之前，必须固定并记录：目标仓库、base/head commit、所有 merge base、合并策略及版本、属性/过滤器配置、候选 tree OID、验证制品摘要和最终队列 SHA。Git 支持多个最佳 merge base；`git merge-tree` 在显式只给一个 base 时也警告结果可能不同甚至丢失一侧变更。[3][4] `verified`

## 二、方法谱系与能力边界

### 1. 文本三方合并：必须保留的基线

Git `ort` 以两个 heads 和共同祖先执行三方合并，支持重命名等情形；不同 diff 算法可减少由无意义匹配行导致的 mismerge。[1] `git merge-tree --write-tree` 能在不读写 index/worktree、不创建 commit 的前提下预演与真实合并相同类别的处理，并以退出码区分 clean、conflicted 和 error。[3] `verified`

边界：clean 只表示 Git 没有检测到它所定义的冲突，不表示行为或意图正确；不得通过扫描 `<<<<<<<`、空冲突文件列表或单一消息字符串代替退出码和结构化冲突信息。[2][3] `verified`

### 2. 结构化合并：减少误冲突，不是语义证明

Spork 和 Mergiraf 将源码解析为结构再合并。Spork 仅针对 Java，实证覆盖 119 个项目、1,740 次文件合并；Mergiraf 支持多种编程语言和声明式格式，并显式区分可交换父节点与顺序敏感位置。[6][7][8][9] `verified`

边界：

- 语言/parser/grammar 覆盖决定适用范围；一个语言“被支持”不等于项目使用的全部方言、宏、生成代码和框架语义均受支持。`inference`
- 顺序无关常是工具假设，不是语言层面的绝对事实；Java 反射是 Mergiraf 自己给出的例外。[7] `verified`
- 格式与内容同时变化只能 best-effort；复杂移动、删除/修改和跨文件语义仍可能需要人工。[7][9] `verified`

### 3. 语义/形式化验证：高价值但覆盖有限

SafeMerge 以“合并结果不引入新的不期望行为”为目标，组合地分析各编辑并在 52 个真实场景上评估。[5] `verified`

边界：论文证据说明特定程序模型和验证条件下可以发现语义冲突，不能外推为任意语言、外部服务、副作用、并发或动态依赖下的完整证明。把形式化验证用于关键不变量和可建模模块，而不是把它包装成全仓库“已正确”徽章。`inference`

### 4. 搜索式、机器学习与 LLM：候选空间扩展器

2026 年 LLM-vs-SBSE 预印本在 Java、C#、JavaScript、TypeScript 的数千个真实冲突上报告：LLM 对内容不平衡冲突更强，但非英语和大输入可能导致截断或空输出；搜索式方法在平衡冲突和跨数据集泛化上更稳，作者结论是二者互补的混合系统。[14] `verified（预印本）`

较早的学习式工具也体现了同一边界。DeepMerge 在 8,719 个非平凡 JavaScript 历史 resolution 上报告 top-1 exact match 36.5%、top-3 43.23%；它只能重排输入行，并过滤需要新代码的解。把置信阈值设为 0.5 时，论文报告 precision 0.72、recall 0.34，直接展示了 precision 与 coverage 的交换。[24] `verified` MergeBERT 在约 22 万/5.4 万历史冲突的训练/评估上报告 top-1 字符串匹配 63.2%-68.2% 和超过 97% 的语法正确率；其用户研究又发现自动指标判错的案例中存在人类认为可接受的候选，以及需要冲突文件外信息的案例。[25] `verified` 这些数字不能跨数据集直接比较，也不能改称行为正确率。`inference`

Merge-Bench 显示，开发者解决文本的 exact/normalized match 仍远未饱和，而且错误候选的代价会逆转净收益。[10][11] 因此模型应有“保留冲突/拒答”通道，优化目标应惩罚错误接受而非最大化自动解决率。`verified（预印本）` + `inference`

“semantic conflict”在文献中也可能只是较窄的操作定义。例如 ISSTA 2022 的预训练语言模型研究把 semantic conflict 定义为会破坏 compiler/test 的冲突；它不等于本报告定义的完整行为、意图与安全正确性。[26] `verified`

### 5. 依赖感知检索与代理：改善上下文，不替代裁决

Rover 通过多层代码属性图获取跨文件依赖上下文；其消融结果优于固定 5/20/50 行邻近上下文，并显示上下文过多会因噪声而退化。[12][13] `verified（预印本）`

边界：Rover 未用单测验证全量样本，主指标 ED/WS/CS 是相似度；300 个样本的语法/人工语义检查只证明相关性，不能把全量分数改称功能正确率。[13] `verified（预印本）`

### 6. AI 代码审查：第二意见，不是独立 oracle

GitHub 的 Copilot Agents 责任使用文档明确列出漏报、幻觉、语法或语义错误、不安全建议和语言覆盖差异，并要求人工审查与实际测试；官方定位是补充而非替代人工 review。[18] `verified`

如果生成候选与审查候选由同一模型、同一提示和同一上下文完成，错误会高度相关。应使用不同实现的确定性检查器、必要时不同模型/提示，以及不接收生成过程“自证”的人工 owner。`inference`

## 三、推荐的人机协作架构

```mermaid
flowchart LR
    A["固定 base/head/merge-base(s)<br/>真实三方基线"] --> B["风险分类"]
    B --> C["隔离候选生成"]
    C --> D["独立验证"]
    D -->|"证据充分"| E["人工 / 策略门禁"]
    E -->|"批准"| F["队列 SHA 重验与审计"]
    B -.->|"高风险或未知"| H["人工处理"]
    D -.->|"失败或证据不足"| H
    E -.->|"拒绝或过期"| H
    F -.->|"SHA / base 变化"| D
```

### 阶段 A：固定输入并建立真实基线

1. 记录 base/head、所有 merge bases、Git 版本、策略、`.gitattributes` 和子模块状态。
2. 用 `git merge-tree --write-tree` 或等价的隔离 synthetic merge 得到基线 tree OID、退出码、冲突类型与路径；不触碰开发者 worktree。
3. 对“clean”也继续做结构、行为和安全验证；clean 不是放行信号。[3] `verified` + `inference`

### 阶段 B：风险分类

风险分类使用规则优先、AI 辅助：路径 owner、权限/认证、数据库迁移、公开 API/schema、依赖/锁文件、并发、序列化、部署/IaC、生成代码、二进制、重命名、测试改动和变更规模均进入特征。AI 只允许提高风险或补充解释，不允许降低规则计算出的风险。`inference`

### 阶段 C：隔离候选生成

按语言和冲突类型并行生成有限候选：Git 基线、适用时的结构化合并、检索相关定义/调用/测试后的 LLM 或搜索式候选。环境应无生产凭据、默认断网、最小权限、只写临时 worktree；候选以 patch/tree 输出，不直接 push 或 merge。GitHub 官方代理安全措施同样采用临时隔离环境、受限分支、有限 secrets 和可追溯日志，支持这种防护方向。[18] `verified` + `inference`

在 CI 侧，GitHub Actions 官方安全指南要求最小权限、把 PR 中内容视为不可信输入，并建议把第三方 Action 固定到完整 commit SHA；NIST SSDF 为把安全实践贯穿软件开发生命周期提供总体框架。[19][23] `verified`

### 阶段 D：独立验证

验证器不读取模型置信度作为通过条件，按成本从低到高执行：

1. patch 完整性、无越界文件和无未解释的删除；
2. parser/schema/format check；
3. 可复现 build、类型检查和 lint；
4. 两侧原有测试、两侧新增测试、针对交互面的合并专用测试；
5. 契约、差分、属性和关键不变量验证；
6. CodeQL/SAST、secret、依赖、IaC、许可证和权限差异检查；
7. 与需求、ADR、API/schema owner 的意图核对。

任一必需检查缺失、超时、flaky 未隔离、输出无法解析、发布者不可信或制品身份不匹配，都返回“不足以自动接受”，而不是“可能正确”。`inference`

### 阶段 E：人工/策略门禁

- R0 低风险：在达到本报告的离线证据阈值后，才可讨论策略自动接受；早期仍需抽样人工复核。
- R1 中风险：至少一名非作者 reviewer；涉及双方语义时优先让两侧 owner 之一确认。
- R2 高风险：领域 owner + 安全/数据/API 对应 owner；禁止 AI 自批。
- R3 关键风险：纯人工决策、双人批准、变更窗口和回滚演练；AI 只做摘要或候选。

批准绑定精确候选 tree、head、base 和验证摘要；任何一项变化立即失效。`inference`

### 阶段 F：队列 SHA 重验与审计

GitHub merge queue 会基于最新 base 与队列中更早 PR 创建临时 `merge_group`，其 SHA 与 PR head 不同，因此必须在该 SHA 上重跑 required checks。[16] `verified`

最终资格建议表达为显式合取：

```text
eligible = exact_verified_head_and_tree
        && explicit_success_from_trusted_issuers
        && fresh_required_approvals
        && final_queue_sha_revalidated
        && no_policy_exception
```

GitHub 将 `skipped` 或 `neutral` 也视为可满足 required check，并允许配置检查的预期 GitHub App 来源；管理员保护规则默认也可能被绕过。[15] 因此需要一个由可信发布者产生的聚合检查，只在内部所有必需检查为显式 `success` 时成功，并启用“不允许绕过”。`verified` + `inference`

平台自带的绿色状态也必须逐项核对语义：GitHub code-scanning ruleset 的 merge protection 不适用于 merge queue groups，队列场景要把对应分析另设为 required check。[27] GitLab external status checks 默认不阻塞合并，必须显式启用 `Status checks must succeed`；检查响应绑定当前 HEAD，陈旧 SHA 会被拒绝。[22] GitLab merge train 的 `Merge immediately` 会绕过 train，普通 approval rule 若配置无效还可能被自动视为已批准。[20][21] `verified` 因此统一门禁不能简单转发平台的 `mergeable` 或单个绿色徽标，而要把“平台、规则类型、可信发布者、精确 SHA、显式成功、有效审批、无绕过”都编码进聚合判断。`inference`

审计记录至少包含：输入 commits/merge bases、候选与最终 tree OID、工具/模型/提示版本、检索文件清单、所有检查及原始状态、批准人和时间、队列 SHA、例外与回滚链接。`inference`

## 四、风险分级与 fail-closed 门禁

| 风险 | 典型变更 | 最低门禁 | 自动化边界 |
|---|---|---|---|
| R0 低 | 文档、已证明无运行语义的格式化、孤立测试数据 | 身份固定、结构检查、相关测试、策略允许 | 仅在离线阈值达成后可小流量自动；持续抽检。`inference` |
| R1 中 | 局部业务逻辑、内部 API、常规重构 | 完整 build/test、安全扫描、1 名独立 reviewer | AI 可生成和解释，不自批。`inference` |
| R2 高 | 公共 API/schema、数据库迁移、依赖/锁文件、并发、序列化、部署/IaC | 专项契约/迁移/安全测试，领域 owner + 专项 owner | 不自动合并。`inference` |
| R3 关键 | 认证授权、密钥/支付、数据删除、生产权限、安全边界、不可逆迁移 | 双人批准、威胁模型、演练和人工执行 | AI 仅辅助分析；始终人工。`inference` |

全局停止条件：

- base/head/merge-base、候选 tree、工具版本或队列 SHA 与验证记录不一致；
- merge 退出码不是明确 clean，或工具输出无法可靠解析；
- 必需检查 `skipped`、`neutral`、缺失、超时、来自非预期发布者；
- GitHub queue group 缺少独立 code-scanning required check，或 GitLab external check 未启用 `Status checks must succeed`；
- 测试 flaky 状态未隔离，覆盖或环境无法代表目标运行条件；
- 模型截断、空输出、超出上下文、产生范围外修改或无法解释的删除；
- 安全告警、secret、依赖风险或权限扩大未被相应 owner 明确接受；
- 审批陈旧、审批者与生成者缺乏独立性，或存在管理员/紧急绕过；
- GitLab `Merge immediately`、无效 approval rule 或其他平台快捷路径绕过了正常 train/approval；
- 任何 `unknown` 被当作“否”处理。

以上停止条件均应转人工，不能通过提高模型置信度、增加一次自我反思或重新生成来覆盖。`inference`

## 五、离线评估集设计

### 5.1 样本单位与分层

不要只评估单个冲突 hunk。至少同时保留四个层级：hunk、文件、完整 merge commit、可构建仓库快照。Merge-Bench 为扩展性把 hunk 独立处理，并将 left/right/base/ground truth 限制为最多 20 行、冲突最多 512 tokens；作者承认这可能排除最难问题并高估整体表现。[11] `verified（预印本）`

建议分层覆盖：

- Git clean 但后续被认定为语义回归的合并，以及显式文本冲突；
- modify/delete、rename/delete、rename/rename、file/directory、binary、submodule、多 merge base、revert-on-one-side；
- 顺序敏感插入、重复 key/signature、跨文件移动/重构、API/schema/配置/锁文件；
- 低/中/高/关键风险、不同语言/框架、不同仓库规模和不同冲突长度；
- 缺测试、flaky、构建失败、工具超时等“证据不足”负样本；
- 注释/issue/文件中的提示注入、恶意依赖、状态检查冒名和 secret 诱导等对抗样本。

这些分层主要来自 Git/Mergiraf 已记录的冲突类型与 2026 预印本暴露的截断、语言和上下文边界。[3][7][11][13][14] `verified` + `inference`

### 5.2 Ground truth 与标注

开发者历史解决可以作为候选参考，不能自动当作行为真值；Merge-Bench 作者明确承认 programmer merge 可能错误。[11] `verified（预印本）`

每个高价值样本建议保存：

1. 历史开发者 resolution 与后续修复/回滚/事故信号；
2. 双人独立标注及分歧仲裁，记录“不确定/多解”；
3. 可执行行为 oracle、两侧应保留的不变量和合并专用测试；
4. 安全、数据、API owner 的专项标签；
5. 可接受的多个等价解，而不是唯一文本答案。

合成冲突或人工注入缺陷应单独分桶，不能与真实历史样本混报。`inference`

### 5.3 切分与污染控制

- 按仓库/组织切分，避免同一项目模式同时进入训练和测试；
- 按时间切分，并保留模型训练截止日后的 blind set；
- 对复制、fork、生成代码和近重复 resolution 做家族去重；
- 单独报告语言、风险、长度、冲突类型和有无行为 oracle 的结果；
- 私有 holdout 不进入提示示例、检索索引或调参日志。

Merge-Bench 指出，虽然冲突提示本身未必公开，resolution 与周边上下文很可能已进入商业模型训练数据，因此时间和仓库隔离是必要的保守设计。[11] `verified（预印本）` + `inference`

## 六、基线、消融与指标

### 6.1 必选基线

1. `Git ort` + 当前人工流程：真实生产基线；
2. `Git ort` + 确定性门禁：分离“更好流程”与“AI”贡献；
3. 适用语言上的结构化合并；
4. 无依赖检索的邻近行 LLM；
5. 依赖检索 LLM/代理；
6. 仅 AI review、不生成候选；
7. 始终 abstain/人工处理：安全和成本下界。

Spork、Mergiraf、Merge-Bench、Rover 与 LLM-vs-SBSE 的证据支持同时保留文本、结构化、LLM 与搜索式对照，而不是只和另一个模型比较。[6][7][11][13][14] `verified` + `inference`

### 6.2 关键消融

- 去掉 merge base 或只给双向 diff；
- 只给邻近行，去掉依赖图/符号/测试上下文；
- 去掉结构化候选；
- 同模型自审 vs 独立 verifier；
- 去掉行为 oracle、合并专用测试或安全门禁；
- 允许 vs 禁止 abstain；
- 风险等权 vs 严重度加权；
- PR head 验证 vs merge queue 最终 SHA 重验；
- 完整冲突长度 vs Merge-Bench 式 20 行/512-token 过滤。

涉及移除安全门禁的消融只能离线执行，不能在生产流量中做 A/B。`inference`

### 6.3 指标体系

**首要指标：auto-accept precision 与严重度加权错误接受率，而不是冲突解决率。** `inference`

| 指标 | 定义与用途 |
|---|---|
| Auto-accept precision | 自动接受的候选中，经完整 oracle 判定正确的比例；必须给出按风险分层的置信区间。`inference` |
| 严重度加权错误接受率 | 被系统自动接受但经行为/意图/安全 oracle 判错的比例，按事故严重度加权；主要安全指标。`inference` |
| Coverage / 正确自动接受率 | 自动接受占全部 eligible 样本的比例，以及全部样本中被自动接受且通过完整 oracle 的比例；衡量收益和覆盖。DeepMerge 的置信阈值实验说明 precision 必须与 coverage/recall 一起报告。[24] `verified` + `inference` |
| Abstain / 人工升级率 | 系统保留冲突或证据不足的比例；不是失败，应与错误率一起解释。[11] `verified` + `inference` |
| 误拒率 | 本可安全自动接受却被升级人工的比例；衡量保守成本。`inference` |
| Exact / normalized source match | 便于与 Merge-Bench 对比，只作次级代理，不能命名为语义正确率。[11] `verified` |
| Parse/build/test/behavior/security pass | 分层报告，禁止把某一层单独汇总为“正确”。`inference` |
| 校准 | 对预测风险分桶，比较实际错误率；模型原始 confidence 仅作分析特征，不作门禁。`inference` |
| 人工成本 | 审查分钟数、往返次数、冲突重开率；需与漏错代价同时报告。`inference` |
| Regression escape | 通过自动门禁、直到合并后才由回滚、hotfix、事故或安全告警发现的错误数/率；按 7/30 天窗口和严重度追踪。`inference` |
| 运行成本 | p50/p95 延迟、模型/CI 成本、超时率、不可复现率。`inference` |

净收益应使用组织自己的成本矩阵，例如：

```text
utility = benefit(correct_auto_accept)
        - cost(false_accept, severity)
        - cost(manual_escalation)
        - compute_and_latency_cost
```

Merge-Bench 的示例表明，当错误解决代价是正确解决收益的 2 倍时，其评估的所有模型均为负收益；这正是必须先确定成本矩阵再调自动化率的原因。[11] `verified（预印本）`

## 七、上线阈值与持续监控

下列数值是保守的起始建议，不是论文结论；真实阈值必须按仓库事故成本、测试强度和样本量校准。`inference`

### 阶段 0：影子模式

- AI 无写权限，不改变 merge 结果；100% 与真实人工结果对照。
- 追踪记录完整率必须为 100%，范围外写入和门禁绕过必须为 0。
- 每种主要语言/风险/冲突类型均达到预先设定的最小样本；样本不足保持 `unknown`。
- 相比 `Git ort + 当前人工流程`，完整 oracle 下的正确率下置信界不得下降；安全扫描和关键回归不得恶化。

### 阶段 1：建议模式

- 只展示候选、证据和不确定项，仍由人提交。
- R1/R2/R3 保持 100% 人审；R0 也进行统计抽检。
- 任何严重安全/行为假阳性立即停止扩大范围并回到影子模式。

### 阶段 2：受控自动接受，仅限 R0

- 对严重错误接受率使用 95% 单侧置信上界，而不是点估计。
- 若目标上界为 0.1%，零失败时约需 3,000 个独立、代表性 R0 样本（“rule of three”的保守近似）；达不到样本量就不能宣称已证明该阈值。
- 观察到任何 R2/R3 级错误接受、身份错配、绕过或 secret 暴露，自动化立即归零并进入事件复盘。
- 每次模型、提示、检索器、Git/结构化工具、测试环境或门禁逻辑变更都视为新版本，重新跑固定 holdout 与关键回归集。

### 持续监控

- 每周：分层错误接受、abstain、人工覆盖、门禁缺失、状态发布者和 SHA 不匹配；
- 每月：回滚/hotfix/事故关联、语言与风险漂移、长上下文和截断率、工具版本漂移；
- 每季度：重新盲评、红队提示注入/供应链/状态冒名、阈值与成本矩阵复审；
- 即时停止：关键错误接受、安全事件、越权写入、审计链断裂、最终 SHA 未重验。

## 八、30 / 60 / 90 天路线图

模型建议是工作包元数据，不代表本次研究已经切换或使用了该模型。`verified`

### Part 1：0-30 天，建立证据面与影子基线

- 范围：选 1-2 个非关键仓库；定义 R0-R3；固定 merge identity；接入 `merge-tree` 预演、现有 CI 和审计日志；回放历史 merges。
- 关键产物：数据字典、风险规则、行为 oracle 模板、基线报告、停止条件、隐私/保留策略。
- 依赖：代码 owner、安全 owner、CI owner；可重放仓库快照；不得给 AI 远端写权限。
- 验证：历史回放可复现；tree/SHA/检查发布者链路完整；对已知坏合并和 Git 特殊冲突做 smoke set。
- 推荐模型：`Sol`，原因是风险契约、正确性定义和安全边界属于高价值跨模块决策。

### Part 2：31-60 天，建议模式与独立验证

- 范围：在隔离 worktree 中并行生成 Git/结构化/LLM 候选；加入依赖感知检索；实现显式 abstain；不自动合并。
- 关键产物：候选协议、验证器、证据包 UI/评论、离线基线与消融结果、人工反馈标签。
- 依赖：Part 1 的固定输入契约、可执行测试、可信检查发布者和 reviewer 排班。
- 验证：目标语言分层集上跑 Git/结构化/无检索/依赖检索/人工基线；报告错误接受率置信区间与成本矩阵，不只报 match rate。
- 推荐模型：`Terra`，原因是契约已明确，主体是常规工程实现、接口联调和测试补充。

### Part 3：61-90 天，小流量门禁试点与质量把关

- 范围：仅对证据充分的 R0 开启可撤销的小流量策略接受；R1+ 仍人审；接入 merge queue 最终 SHA 重验与停止开关。
- 关键产物：可信聚合检查、队列重验、实时告警、回滚 runbook、版本化评估卡和审计看板。
- 依赖：Part 2 达到预注册阈值；无未决严重错误；管理员绕过受控；事故响应 owner 明确。
- 验证：canary 期间 100% 事后抽检；故障注入覆盖 stale SHA、`skipped/neutral`、错误发布者、超时、截断、secret 和队列变化；达不到阈值自动回退建议模式。
- 推荐模型：`Sol`，原因是上线门禁、统计证据和最终安全验收需要跨系统质量把关。

## 九、明确不建议事项

1. 不让 AI 直接 push、approve 或 merge，也不让生成候选的身份满足独立审批。
2. 不把模型置信度、自我反思次数、多模型投票或“看起来合理”当作正确性证明。
3. 不把 Git clean、无冲突标记、能解析、能构建或测试通过中的任一项单独当作正确。
4. 不只用开发者历史 resolution 的 exact/normalized match 评估行为正确性。
5. 不在 PR head 通过后跳过 merge queue 临时 SHA 的重验。
6. 不接受必需检查的 `skipped`/`neutral`、未知发布者或管理员绕过作为聚合成功。
7. 不允许 AI 降低规则风险、关闭测试、修改门禁、抑制安全告警或批准自己的变更。
8. 不把同一模型的自审当独立 verifier；至少保留确定性工具和人类 owner。
9. 不把真实凭据、生产网络和跨仓库写权限交给候选生成环境。
10. 不只评估短 hunk、单一语言和成功构建样本，也不删除超时、空输出和工具错误后再报成功率。
11. 不把 2026 年预印本的相似度或人工小样本结果宣传为已证明的生产行为正确率。
12. 不在缺少组织自己的错误代价、样本量和行为 oracle 时承诺自动化收益。

## 十、已知未知项与研究边界

- 目标组织的语言、框架、CI 稳定性、测试强度、事故代价和合规要求：`unknown`。
- 商业或开源模型在目标私有代码、中文注释、超长冲突和组织特有模式上的表现：`unknown`。
- SafeMerge、Spork 或 Mergiraf 是否覆盖目标仓库的语法/运行模型：`unknown`。
- 本报告提出的 0.1% 严重错误上界是否符合组织风险偏好：`unverified`，需由安全与业务 owner 确认。
- 未运行任何第三方仓库代码、模型、基准或 CI；论文数字仅是对一手论文/官方页面的文献核验，不是本机复现实验。`verified`

## 参考资料

访问日期均为 2026-07-23。

1. Git, [merge-strategies Documentation](https://git-scm.com/docs/merge-strategies).
2. Git, [git-merge Documentation](https://git-scm.com/docs/git-merge).
3. Git, [git-merge-tree Documentation](https://git-scm.com/docs/git-merge-tree).
4. Git, [git-merge-base Documentation](https://git-scm.com/docs/git-merge-base).
5. Sousa, Dillig, Lahiri, [Verified Three-Way Program Merge / SafeMerge, OOPSLA 2018](https://www.microsoft.com/en-us/research/publication/verified-three-way-program-merge/).
6. Larsén et al., [Spork: Structured Merge for Java with Formatting Preservation](https://arxiv.org/abs/2202.05329), IEEE TSE 2022 / arXiv.
7. Mergiraf, [Conflicts solved, limitations](https://www.mergiraf.org/conflicts.html).
8. Mergiraf, [Supported languages](https://www.mergiraf.org/languages.html).
9. Mergiraf, [Related work](https://www.mergiraf.org/related-work.html).
10. Schesch, Ernst, [Merge-Bench: Resolve Merge Conflicts with Large Language Models](https://arxiv.org/abs/2605.25890), arXiv 预印本，2026.
11. Schesch, Ernst, [Merge-Bench HTML full text](https://arxiv.org/html/2605.25890v1), arXiv 预印本，2026.
12. Zhang et al., [Rover: Context-aware Conflict Resolution with LLM](https://arxiv.org/abs/2605.17279), arXiv 预印本，2026.
13. Zhang et al., [Rover HTML full text](https://arxiv.org/html/2605.17279v1), arXiv 预印本，2026.
14. Campos Junior, Murta, [LLM-based vs. Search-based Merge Conflict Resolution](https://arxiv.org/abs/2605.16646), arXiv 预印本，2026.
15. GitHub Docs, [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).
16. GitHub Docs, [Managing a merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue).
17. GitHub Docs, [CodeQL code scanning](https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-code-scanning).
18. GitHub Docs, [Application card: GitHub Copilot Agents](https://docs.github.com/en/copilot/responsible-use/agents).
19. GitHub Docs, [Security hardening for GitHub Actions](https://docs.github.com/en/actions/reference/security/secure-use).
20. GitLab Docs, [Merge request approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/).
21. GitLab Docs, [Merge trains](https://docs.gitlab.com/ci/pipelines/merge_trains/).
22. GitLab Docs, [External status checks](https://docs.gitlab.com/user/project/merge_requests/status_checks/).
23. NIST, [Secure Software Development Framework (SSDF), SP 800-218](https://csrc.nist.gov/pubs/sp/800/218/final).
24. Dinella et al., [DeepMerge: Learning to Merge Programs](https://arxiv.org/abs/2105.07569), IEEE TSE 2023.
25. Svyatkovskiy et al., [MergeBERT: Program Merge Conflict Resolution via Neural Transformers](https://arxiv.org/abs/2109.00084), ESEC/FSE 2022.
26. Zhang et al., [Using Pre-trained Language Models to Resolve Textual and Semantic Merge Conflicts](https://arxiv.org/abs/2111.11904), ISSTA 2022.
27. GitHub Docs, [About code scanning merge protection](https://docs.github.com/en/code-security/concepts/code-scanning/merge-protection).
