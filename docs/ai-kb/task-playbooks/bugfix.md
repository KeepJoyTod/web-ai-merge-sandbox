# Bugfix playbook

### Metadata

- scope: `project`
- status: `unverified`
- tags: `bugfix`, `playbook`, `verification`
- keywords: `复现`, `回归检查`, `最小修复`
- aliases: `缺陷修复流程`
- symptoms: `出现可复现错误或行为回归`
- modules: `tests`, `source`
- task_type: `bugfix`
- source_paths: `task-playbooks/bugfix.md`
- evidence: 模板流程本身，待具体项目任务验证。
- verification: 执行最近的回归测试或最小复现命令。
- expires_when: 缺陷处理流程或验证要求变化时。

1. Reproduce or collect direct evidence.
2. Identify the smallest responsible boundary.
3. Implement a scoped fix.
4. Run the nearest useful regression check.
5. Record reusable, verified findings without raw private data.
