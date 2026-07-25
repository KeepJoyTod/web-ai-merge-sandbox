# Review playbook

### Metadata

- scope: `project`
- status: `unverified`
- tags: `review`, `playbook`, `risk`
- keywords: `正确性`, `安全`, `回归`, `测试缺口`
- aliases: `代码审查流程`
- symptoms: `需要审查变更行为或方案风险`
- modules: `source`, `tests`, `configuration`
- task_type: `review`
- source_paths: `task-playbooks/review.md`
- evidence: 模板流程本身，待具体项目审查任务验证。
- verification: 检查变更 diff、附近契约和相关测试。
- expires_when: 审查范围、风险优先级或证据要求变化时。

1. Establish the requested review scope and evidence source.
2. Inspect changed behavior and nearby contracts.
3. Prioritize correctness, security, regressions, and missing tests.
4. Cite concrete files and lines.
5. Separate verified findings from inference and unverified risk.
