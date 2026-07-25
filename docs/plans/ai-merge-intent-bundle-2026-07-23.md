# AI 合并意图上下文包：实现计划与协作记录

日期：2026-07-23

## 目标

实现一个零第三方依赖的本地 Python CLI。用户提供 Git 仓库、`left` ref 和 `right` ref 后，工具固定 commit/tree SHA，计算 merge base，导出可安全交给 AI 的三方快照、双侧 diff、提交意图线索、合并预演、配置和结构化 manifest。

运行入口：`py -3.12 -m ai_merge_bundle`

## Part 1：契约与安全边界

- 范围：定义 manifest、意图模板、路径选择、敏感文件排除、多 merge-base 与错误处理行为。
- 负责人/角色：主 Agent 保留最终决策；子 Agent `contract_reviewer` 只读审查，不修改文件。
- 允许修改文件：无。
- 关键产物：字段建议、失败条件、威胁与遗漏清单。
- 依赖：现有研究报告；Git 官方三方合并语义。
- 验收：契约固定 `base/left/right` commit/tree、配置和 artifact 路径；未知或歧义必须 fail-closed。
- 推荐模型：`Sol`，原因是输入身份、安全边界和多 merge-base 属于高风险契约决策。
- 回传：已读证据、建议、命令与观察、风险、`inference` / `unverified` / `unknown`。

## Part 2：核心 CLI 实现

- 范围：Git 命令封装、ref/base 解析、路径筛选、快照/diff/log/merge-tree 采集、manifest 与 prompt 生成。
- 负责人/角色：主 Agent。
- 独占文件所有权：`ai_merge_bundle/**`、`知识库/docs/ai-merge-bundle.md`。
- 关键产物：可直接运行的 CLI 与用户文档。
- 依赖：Part 1 契约；Part 3 测试接口。
- 验收：`py -3.12 -m ai_merge_bundle --help`；在临时仓库生成完整 bundle。
- 推荐模型：`Terra`，原因是契约明确后属于常规 CLI、文件和 Git 集成实现。

## Part 3：测试先行

- 范围：构造临时 Git 仓库，测试正常分叉、冲突预演、显式 base、敏感路径排除、输出目录保护和错误输入。
- 负责人/角色：子 Agent `test_author`。
- 独占文件所有权：`tests/**`；主 Agent 在交付前不修改这些文件。
- 关键产物：标准库 `unittest` 测试。
- 依赖：本计划定义的 CLI/manifest 契约；可先写失败测试。
- 验收：`py -3.12 -m unittest discover -s tests -v`；实现前允许因模块缺失失败，实现后必须通过。
- 推荐模型：`Luna`，原因是测试矩阵和临时仓库夹具目标明确、规则稳定、可机械验证。
- 回传：已读文件、已改文件、实际命令与结果、风险、假设标签。

## Part 4：独立安全审查与集成验证

- 范围：检查命令注入、路径穿越、secret 泄露、破坏性覆盖、歧义 base、二进制/大文件与输出可追溯性。
- 负责人/角色：子 Agent `security_reviewer` 只读审查；主 Agent 修复并最终验证。
- 允许修改文件：无。
- 关键产物：按严重度排序的发现或明确无发现结论。
- 依赖：Part 2 初版实现。
- 验收：全部高/中风险发现关闭；测试、帮助命令和临时仓库 smoke 均通过。
- 推荐模型：`Sol`，原因是最终质量把关涉及安全、数据泄露和 Git 边界条件。
- 回传：证据、发现、建议、命令与结果、残余风险、事实标签。

## Part 5：对抗边界测试

- 范围：验证 rename 任一端选择会纳入完整变更；恶意 external diff、textconv、filter、自定义 merge driver 不会执行 sentinel；artifact 哈希可复算；危险输出位置继续 fail-closed。
- 负责人/角色：子 Agent `adversarial_tester`；主 Agent保留测试整合和最终验证责任。
- 独占文件所有权：`tests/test_security_boundaries.py`；不得修改实现文件或 `tests/test_ai_merge_bundle.py`。
- 关键产物：标准库 `unittest` 对抗测试及实际运行证据。
- 依赖：Part 2 初版实现与已冻结 manifest；若发现实现缺陷，仅回传，不得跨所有权修复。
- 验收：`py -3.12 -m unittest tests/test_security_boundaries.py -v`，随后由主 Agent 执行全套 discover。
- 推荐模型：`Terra`，原因是攻击面已由 `Sol` 审查定义，夹具实现和断言属于边界明确的中等复杂度测试工作。
- 回传：已读证据、已改文件、命令与观察、发现、残余风险，以及 `inference` / `unverified` / `unknown` 标注。

## Part 6：实现正确性复审

- 范围：只读检查 ref/base 固定、rename/delete/type-change 建模、三方快照与 patch 一致性、manifest 事实口径、错误清理和并发漂移窗口。
- 负责人/角色：子 Agent `implementation_reviewer` 只读审查；主 Agent独占全部实现修复。
- 允许修改文件：无。
- 关键产物：按严重度排序、带文件行号和可复现实例的发现；无发现时明确说明剩余测试缺口。
- 依赖：当前初版实现、14 项基础测试和 Part 1 契约。
- 验收：主 Agent逐项核验发现，修复成立项并执行完整测试。
- 推荐模型：`Sol`，原因是三方 Git 语义、证据完整性和错误口径需要跨模块高风险判断。
- 回传：已读文件、实际命令与结果、发现、未解决风险和事实标签；不得修改文件。

## 明确范围

- 不调用任何 AI、GitHub/GitLab API 或外部网络。
- 不读取凭据，不 push、不 commit、不修改目标仓库。
- 不导出完整仓库；只处理选定或双侧发生变化的路径。
- 默认排除常见 secret 路径、二进制和超限文件，并在 manifest 中记录排除原因。
- 输出目录已存在时拒绝运行，不提供强制覆盖参数。
- 自动发现多个 merge base 时拒绝任选其一，要求用户显式提供共同祖先。

## 主 Agent 集成责任

- 决定并冻结公共契约，协调文件所有权，检查所有子 Agent 证据。
- 按薄切片执行：先运行失败测试，再实现 ref/base 与 manifest，再加入 artifacts，最后完成安全审查。
- 当前目录不是有效 Git 仓库，因此本任务不创建提交；最终明确报告该限制。

## 协作异常与替代安排

- `security_reviewer` 第二轮实现审查与 `implementation_reviewer` 首轮审查均因服务端 `429 Too Many Requests` 未产出可用结论，不能视为已完成验收。
- 替代负责人/角色：子 Agent `final_reviewer` 合并执行 Part 4 与 Part 6 的只读复审；允许修改文件仍为无，产物、依赖、验收和回传格式沿用上述两个 Part。
- 若替代复审仍因服务端限流失败，主 Agent依据已读取实现、18 项测试、CLI smoke 和恶意配置 sentinel 证据完成审查，并在最终风险中明确该外部限制。

## Part 7：终审缺陷关闭与发布证据复核

- 范围：关闭终审确认的敏感 rename、Unicode 转义、内容扫描状态、路径范围披露、历史截断、输出初始化和本地路径声明问题；补齐跨分支 rename/copy 端点闭包，并重新执行完整验证。
- 负责人/角色：主 Agent 负责实现、共享决策、整合和最终验证；子 Agent `regression_test_author` 负责安全回归；子 Agent `knowledge_curator` 负责知识库条目核对与最小更新；子 Agent `closure_reviewer` 先只读分析路径闭包数据流，随后只读检查集成差异。
- 文件独占所有权：主 Agent 独占 `ai_merge_bundle/**`、本计划和 `知识库/docs/ai-merge-bundle.md`；`regression_test_author` 独占 `tests/test_security_boundaries.py`；`knowledge_curator` 独占 `知识库/docs/ai-kb/architecture.md`、`知识库/docs/ai-kb/commands.md`、`知识库/docs/ai-kb/common-issues.md`。各角色不得修改范围外文件。
- 只读范围：`closure_reviewer` 可读取实现、测试和文档，但不得修改任何文件；预期产物为闭包算法建议、边界案例和带路径/行号的复审发现。
- 关键产物：路径端点传递闭包实现；四类安全回归；准确的命令、架构和常见问题知识条目；最终 CLI smoke 与 artifact 哈希复算证据。
- 依赖：Part 4/6 的 `final_reviewer` 发现；当前未验证修复；主 Agent 冻结的 manifest 与安全契约。
- 验收命令：`Get-ChildItem ai_merge_bundle -Filter *.py | ForEach-Object { py -3.12 -m py_compile $_.FullName }`、`py -3.12 -m unittest discover -s tests -v`、`py -3.12 -m ai_merge_bundle --help`，以及临时 Git 仓库的完整 SHA smoke 和 artifact SHA-256 复算。
- 回传格式：每个子 Agent 必须列出已读证据、已改或建议内容、实际命令与观察结果、未解决风险，并对假设标注 `inference`、`unverified` 或 `unknown`。
- 推荐模型：实现与最终把关使用 `Sol`，因为涉及跨分支图闭包和防泄漏边界；回归测试使用 `Terra`，因为攻击场景已明确但夹具存在中等复杂度；知识库更新使用 `Luna`，因为属于基于已验证证据的结构化同步。
