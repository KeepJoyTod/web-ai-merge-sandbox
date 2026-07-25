# Implementation playbook

### Metadata

- scope: `project`
- status: `unverified`
- tags: `implementation`, `playbook`, `verification`
- keywords: `接口`, `依赖`, `实现`, `验证`
- aliases: `功能改造流程`
- symptoms: `需要实现新功能或跨模块改造`
- modules: `source`, `tests`, `configuration`
- task_type: `implementation`
- source_paths: `task-playbooks/implementation.md`
- evidence: 模板流程本身，待具体项目任务验证。
- verification: 执行聚焦测试、lint、类型检查或构建。
- expires_when: 项目实现流程或验证入口变化时。

1. Read repository constraints and relevant knowledge entries.
2. Confirm interfaces, dependencies, and validation entry points.
3. Implement the smallest complete change within existing boundaries.
4. Run focused tests, lint, type checks, or build as appropriate.
5. Record only reusable, verified knowledge.
