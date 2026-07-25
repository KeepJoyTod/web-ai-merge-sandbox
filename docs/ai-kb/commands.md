# Commands

## 命令条目字段模板

### Metadata

- scope: `project`
- status: `unverified`
- tags: `command`, `verification`, `project-knowledge`
- keywords: `命令入口`, `前置条件`, `验证`
- aliases: `运行入口`
- symptoms: `需要确认可执行命令或验证结果`
- modules: `scripts`
- task_type: `automation`
- source_paths: `relative/path.md`; `command-name`
- evidence: 待本轮执行命令并观察输出。
- verification: `<command>`；记录实际 exit code 和关键输出。
- expires_when: 命令入口、依赖版本或项目脚本发生变化时。

## AI Merge 本地验证入口

### Metadata

- scope: `project`
- status: `verified`
- tags: `command`, `ai-merge`, `unittest`, `gitleaks`
- keywords: `test_runner.py`, `Gitleaks`, `PowerShell`, `Makefile`, `unit`, `integration`, `verification`
- modules: `tools/test_runner.py`; `tools/Invoke-AiMergeVerify.ps1`; `Makefile`; `tests`; `ai_merge_bundle`; `ai_merge_platform`
- task_type: `verification`
- source_paths: `tools/test_runner.py`; `tools/Invoke-AiMergeVerify.ps1`; `Makefile`; `tests`
- evidence: 2026-07-25 安装并核验 Gitleaks 8.30.1 后，统一 runner 按 `secret-scan -> unit -> bundle -> integration` 完整执行 `verify`。最新本轮结果：Gitleaks 全历史扫描退出 0、unit 127/127、bundle 18/18、integration 47/47，总退出码 0、耗时 335.2 秒。Makefile 与 PowerShell shim 均验证为委托同一 Python runner 的薄入口。
- verification: 在项目根运行以下命令并记录结果。
- expires_when: Python 版本、Makefile target、测试目录或 Git 依赖变化时。

```powershell
py -3.12 tools\test_runner.py verify
```

固定安装独立扫描器：

```powershell
winget install --id Gitleaks.Gitleaks --exact --version 8.30.1 --source winget --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
gitleaks version
```

Windows PowerShell 薄入口：

```powershell
.\tools\Invoke-AiMergeVerify.ps1 verify
```

GNU Make 可用时可运行 `make verify`；该 target 仅委托 Python runner，不维护独立测试命令。当前机器不需要安装 GNU Make，Python runner 是跨平台行为核心。可单独运行 `secret-scan`、`test-unit`、`test-bundle` 或 `test-integration`。

集成测试会创建临时本地 Git 仓库/worktree；它不应在未经批准的不可信外部 PR checkout 中执行。完整 `verify` 的正常耗时可超过 5 分钟，不要再用 60/120 秒的外层超时包裹。
