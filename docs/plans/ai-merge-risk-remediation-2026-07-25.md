# AI Merge 迁移后风险修复计划（2026-07-25）

## 目标

解决迁移验收中的三项风险：Windows Git 集成测试被外层超时误判并残留进程、GNU Make 本机不可用、本项目尚未纳入本地 Git 版本管理。

## Part 1：Git 超时诊断与子进程审计

- 范围：`tests/integration/**`、`tests/test_*.py`、`ai_merge_bundle/gitrepo.py`、`ai_merge_platform/verify/worktree.py`、`ai_merge_platform/candidates/git_baseline.py`。
- 负责人：Git Timeout Audit Agent（只读）。
- 允许修改：无。
- 产物：所有 Git/subprocess 调用的 timeout、stdin、环境、清理行为清单；最小修复建议。
- 依赖：现有 integration tests。
- 验证：静态 `rg` 与源文件读取；不得运行外部仓库代码。
- 推荐模型：`Terra`，因为需要跨多个 Python 边界做常规实现审计。

## Part 2：Windows 统一验证入口审计

- 范围：`Makefile`、README、项目内脚本与本机已有 make/winget/git/pwsh 工具。
- 负责人：Build Entry Audit Agent（只读）。
- 允许修改：无。
- 产物：无需不透明安装脚本的 Makefile/PowerShell 共用入口方案，及 GNU Make 的可审计安装选项。
- 依赖：本机工具发现结果。
- 验证：`Get-Command`、工具版本和静态 target 对照。
- 推荐模型：`Luna`，因为主要是规则化工具盘点与命令映射。

## Part 3：TDD 修复与统一入口

- 范围：主 Agent 独占所有修改文件；优先建立红色回归，再最小修复 Git 超时/清理和 Windows 入口。
- 负责人：主 Agent。
- 产物：安全子进程边界、共用验证脚本、Makefile 委托、回归测试和知识库更新。
- 依赖：Part 1/2 审计与原始全量集成结果。
- 验证：目标回归、unit、bundle、integration 与进程残留检查。
- 推荐模型：`Sol`，因为需区分环境误判与真实代码风险并统一跨平台行为。

## Part 4：本地 Git 初始化与最终验收

- 范围：仅 `D:\Java\723\代码合并`；不添加 remote、不提交、不推送。
- 负责人：主 Agent。
- 产物：`main` 本地仓库和 `chore/codex-risk-hardening-20260725` 工作分支。
- 依赖：目标目录内容与 `.gitignore` 验证。
- 验证：`git status --short --branch`、未跟踪 secret/cache 扫描、最终测试证据。
- 推荐模型：`Terra`，因为是边界明确的常规版本管理任务。

## 文件所有权与协作审计

- 两个子 Agent 只读，不修改文件。
- 主 Agent 独占代码、测试、脚本、文档和 Git 初始化。
- 禁止系统级 package 安装、GitHub 写入、remote 添加、commit 或 push，除非本轮重新获得明确授权。

## 执行结果

- Part 1：已确认主要误判来自 60/120 秒外层超时；原始 integration 47/47 通过，耗时 236.155 秒。同时修复 `ai_merge_platform/verify/worktree.py` 的真实风险：Git 调用增加 30 秒 timeout 和 `GIT_TERMINAL_PROMPT=0`。
- Part 2：已建立 `tools/test_runner.py` 作为唯一行为核心；`tools/Invoke-AiMergeVerify.ps1` 与 `Makefile` 均为薄委托。本机无需安装 GNU Make。
- Part 3：已按 RED → GREEN 增加 runner、超时进程树清理、Git 环境和 Makefile 委托测试。统一 `verify` 通过 unit 108/108、bundle 18/18、integration 47/47，退出码 0，总耗时 366.3 秒；PowerShell `test-unit` 入口通过 108/108。
- Part 4：已在目标目录初始化本地 Git，并切换到 `chore/codex-risk-hardening-20260725`。最终检查确认所有项目文件仍为未跟踪状态、敏感/缓存文件名扫描无命中、验证进程无残留；未添加 remote、未 commit、未 push。

## Part 5：本地可恢复基线

- 范围：`D:\Java\723\代码合并` 全部未跟踪项目文件及本地 Git metadata。
- 工作包 A／Sensitive Artifact Audit Agent：只读审计敏感内容、缓存、构建产物和异常大文件；允许修改文件：无；验收命令为未跟踪文件清单、文件体积与模式扫描；回传证据、命令、风险和事实标注。
- 工作包 B／Baseline Review Agent：只读审查初始提交范围、`.gitignore`、Git hooks/remotes/config 和可审查性；允许修改文件：无；验收命令为 Git 状态、忽略规则与结构检查；回传证据、命令、风险和事实标注。
- 主 Agent：独占本文件、Git index 和本地 commit；负责整合审计结论、显式暂存、复跑最小验证并创建单一本地恢复点。
- 依赖：Part 1–4 已验证结果；不得添加 remote、push、创建 GitHub 对象或修改系统级 Git 配置。
- 产物：敏感文件门禁证据、明确 staged 清单、本地初始提交 SHA 和提交后 clean 状态。
- 验证：`git diff --cached --check`、`py -3.12 tools\test_runner.py test-unit`、`git status --short --branch`、`git show --stat --oneline --summary HEAD`。
- 推荐模型：审计工作包使用 `Terra`，因为是边界明确的常规静态审查；主 Agent 使用 `Sol` 完成提交边界和最终质量把关。
- 审计处置：新增 `.gitattributes` 固定文本为 LF；补强 `.gitignore` 对虚拟环境、静态分析缓存、IDE 文件和私钥容器的排除，并显式允许 `.env.example`。没有引入网络安装或第三方 secret scanner。
- 执行结果：显式暂存并审查 112 个文件，`git diff --cached --check` 无输出，staged 高置信凭据扫描仅命中已确认的负向测试 fixture，敏感文件名为 0，unit 108/108 通过。本地 root commit 为 `ffe018e794e8daea516688947ccde37f106923d0`；未设置 remote，未 push 或写 GitHub。

状态：全部 Part 均为 `verified`。
