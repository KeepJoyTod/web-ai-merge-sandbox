# Architecture and boundaries

## Metadata 示例

### Metadata

- scope: `project`
- status: `unverified`
- tags: `architecture`, `project-knowledge`, `boundary`
- keywords: `模块边界`, `目录结构`, `术语`
- aliases: `组件边界`
- symptoms: `需要确认某职责归属或模块关系`
- modules: `src/example`
- task_type: `analysis`
- source_paths: `relative/path.md`
- evidence: 待在当前工作区读取并复核的结构证据。
- verification: `rg --files`; 读取相关源码、配置或测试。
- expires_when: 项目目录、模块边界或核心术语发生变化时。

## AI Merge 平台结构

### Metadata

- scope: `project`
- status: `verified`
- tags: `architecture`, `ai-merge`, `fail-closed`
- keywords: `base left right`, `evidence`, `candidate`, `verification`, `shadow`
- modules: `ai_merge_bundle`, `ai_merge_platform`, `tests`, `docs/contracts`
- task_type: `analysis`, `implementation`
- source_paths: `README.md`; `ai_merge_bundle`; `ai_merge_platform`; `tests`
- evidence: 2026-07-25 迁移后读取目标目录并核对 Python import 与测试结构。
- verification: `rg --files ai_merge_bundle ai_merge_platform tests docs`；运行 `docs/ai-kb/commands.md` 中的测试。
- expires_when: 包边界、候选阶梯、验证器或 GitHub handoff 契约变化时。

`ai_merge_bundle` 负责固定 B/L/R committed objects 和生成受控 artifact；`ai_merge_platform` 负责 eligibility、Git baseline、模型候选、隔离验证与 GitHub handoff。`ai_merge_platform` 直接依赖 `ai_merge_bundle`，反向不依赖团队知识库。

平台输出只分为 candidate/ready 或 abstain/failure。`ready` 不是授权，真实合并仍依赖受信 GitHub 控制面、Code Owner 和 merge queue final SHA 重验。
