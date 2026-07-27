# AI Merge 代码合并平台

本目录整合了当前对话中形成的 AI Merge 代码、测试、契约、执行计划和研究材料。核心目标是：固定三方 `base / left / right`，按 `Git ort -> 规则/AST（适用时）-> AI candidate/abstain -> 隔离验证 -> 人工门禁 -> merge queue final SHA 重验` 的顺序生成并验证候选合并。

## 当前能力

- 生成受控三方证据包并绑定精确 commit/tree OID。
- 在隔离 Git object database 中执行确定性 `merge-tree` baseline。
- 按固定顺序选择 Git 或模型候选，并在未知/异常场景 fail-closed。
- 在隔离 worktree 中应用候选、重算 result tree 并生成验证报告。
- 生成纯内存 Shadow handoff 与 candidate bot-fork write plan。

当前仍是候选与验证平台，不具备生产自动合并权限。GitHub App、bot fork 发布器、OIDC/token、防重放存储、Code Owner 审批和 merge queue final-SHA gate 尚未完整落地或验证。

## 目录

- `ai_merge_bundle/`：三方证据包工具。
- `ai_merge_platform/`：evidence、candidate、model、verifier、GitHub handoff 等平台模块。
- `tests/`：仅包含 AI Merge 的单元与集成测试。
- `docs/`：契约、决策、计划、研究和项目知识库。
- `tools/migration/`：本次迁移的一次性受控脚本与记录。

`D:\Java\723\知识库\archives\target\KeepJoyTod-web` 等业务仓库快照未迁入本项目；历史计划中的旧路径仅代表迁移前证据位置。

## 运行入口

前置要求：Python 3.12、Git，以及位于 `PATH` 的 Gitleaks 8.30.1。Gitleaks
对完整 Git history 执行独立凭据扫描；缺失工具或任意非零退出都会阻断 `verify`。

统一入口是根目录 `Makefile`：

```bash
make secret-scan
make test-unit
make test-bundle
make test-integration
make verify
```

Windows 当前若没有 GNU Make，使用同一个 Python runner：

```powershell
py -3.12 tools\test_runner.py verify
# 或使用无业务逻辑的 PowerShell shim
.\tools\Invoke-AiMergeVerify.ps1 verify
```

Makefile 和 PowerShell shim 都只委托 `tools/test_runner.py`，避免多套命令漂移。runner
固定按 `secret-scan -> unit -> bundle -> integration` 执行，为每个 target 设置独立上限，
并在 timeout/中断时回收其精确子进程树。Gitleaks 使用 `--redact=100` 且不继承宿主 token、
代理或模型配置。测试会创建临时本地 Git 仓库/worktree；不得在未经批准的不可信外部 PR
checkout 中执行。
