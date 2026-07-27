# AGENTS.md

## 项目定位

这是 AI 辅助代码合并的候选生成与验证平台。平台默认 fail-closed：AI 只可生成候选或弃权，不能把 Git clean、模型输出或本地测试单独视为生产可合并证明。

## 开始任务前

1. 读取 `docs/ai-kb/INDEX.md`，再按任务加载相关条目。
2. 涉及三方证据时读取 `docs/ai-kb/task-playbooks/ai-merge-bundle.md` 与 `docs/ai-merge-bundle.md`。
3. 当前代码、配置、命令和测试结果优先于历史计划；未验证事实使用 `inference`、`unverified` 或 `unknown`。

## 安全边界

1. 未经明确批准，不调用真实 GitHub 写 API，不创建或更新 branch、PR、App、Ruleset、secret、check 或 merge queue。
2. 不向模型发送 token、secret、原始私密 payload 或未审查 artifact。
3. 不把 `archives/` 中的业务仓库快照复制进本项目，也不执行不可信外部 PR 代码。
4. 上游默认分支保持只读；candidate writer 的 `ready` 仅表示未来发布器可尝试创建 draft candidate。

## 验证

优先使用 `py -3.12 tools\test_runner.py verify`。PowerShell 和 Makefile 入口只委托该 runner；具体 target、超时与已验证结果见 `docs/ai-kb/commands.md`。每次验证仍需记录实际 exit code、测试数量、耗时和环境限制。
