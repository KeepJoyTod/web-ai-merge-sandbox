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

阶段状态：Part 1–5 均为 `verified`。

## Part 6：独立凭据扫描与 Sandbox 远端接入

- 范围：本地 `D:\Java\723\代码合并`、只读核验 `KeepJoyTod/web-ai-merge-sandbox`；禁止直接写 `KeepJoyTod/web`。
- 工作包 A／Secret Scanner Audit Agent：只读核验 Gitleaks 的可审计安装来源、版本固定、命令与退出码；允许修改文件：无；不得安装软件或回显疑似 secret；回传来源、命令、风险和推荐落地路径。
- 工作包 B／Sandbox Lineage Audit Agent：只读核验 sandbox 可访问性、默认分支/refs/历史与本地 root history 的兼容性；允许修改文件：无；不得添加 remote、fetch、push、创建 branch/PR；回传安全接入方案和明确阻塞。
- 主 Agent：独占本计划、本地 Git config/index/commit 和后续安全脚本；审计通过后安装固定来源 scanner、执行全历史扫描，再决定是否能安全添加 `origin` 和推送新分支。
- 依赖：Part 5 root commit；GitHub 写入只能面向既有私有 sandbox，且不得改写远端历史或写默认分支。
- 产物：第二扫描引擎证据、远端 lineage 证据、最小 remote/branch/PR 接入结果或明确 fail-closed 阻塞。
- 验证：`gitleaks version`、对当前 Git history 的扫描退出码、`git ls-remote`、`git status --short --branch`、远端 branch/PR 的精确 SHA 核对。
- 推荐模型：`Terra` 负责来源与 lineage 规则化审计；主 Agent 使用 `Sol` 处理不相关历史、权限和外部写入边界。
- 扫描器结果：已按用户范围安装并核验 Gitleaks 8.30.1；WinGet 验证官方资产 SHA256。runner 新增 fail-closed `secret-scan`，全历史扫描固定 `--redact=100`、120 秒双重 timeout，并移除宿主 token/代理环境。升级后的完整 `verify` 通过：Gitleaks 退出 0、unit 109/109、bundle 18/18、integration 47/47，总耗时 271 秒。
- 远端结果：浏览器与认证 fetch 均确认私有 `KeepJoyTod/web-ai-merge-sandbox` 的 `main` 为 `27902f91fbbcb5441317066020cb42f2aa6ff75f`；已添加本地 `sandbox` remote。`git merge-base` 退出 1，证明本地 root history 与 sandbox 不相关，禁止直接推当前分支。
- 集成结果：已从精确 `sandbox/main` 创建隔离 worktree 分支 `chore/codex-ai-merge-platform-bootstrap-20260725`，使用不相关历史 merge 保留两侧 lineage；唯一 README add/add 冲突已人工解决，远端 `.github/workflows/ai-merge-shadow.yml` 与 main 完全一致。merge commit `8bf0fe86ecf0deb7f733bd13e704b8cf4ca1136e` 的两个 parent 精确为 `27902f91fbbcb5441317066020cb42f2aa6ff75f` 和 `c0d3ac34a37e2c47d8baab4d2b0c126a2f45fb71`。集成 worktree 的 Gitleaks/staged/whitespace 门禁与完整 `verify` 全部通过，耗时 312 秒；远端分支已创建并指向该 merge commit，未写 main、未 force。

状态：Part 1–5 `verified`；Part 6 的 scanner、远端 lineage、集成分支和 Draft PR 创建为 `verified`。

## Part 7：Sandbox Draft PR 与 Shadow 门禁证据

- 目标仓库：私有 sandbox `KeepJoyTod/web-ai-merge-sandbox`；未写 `KeepJoyTod/web`。
- Draft PR：`https://github.com/KeepJoyTod/web-ai-merge-sandbox/pull/2`，标题为 `chore: bootstrap verified AI Merge platform`。
- 分支边界：base 为 `main`，head 为 `chore/codex-ai-merge-platform-bootstrap-20260725`；PR 创建时 head 为 `2e2ca3c32b3443aea56ddcce1c5c8709e39795ea`。
- 创建状态：GitHub 页面明确显示 `Draft` 和 `This pull request is still a work in progress`；未执行 merge、未写默认分支、未修改 Ruleset、未 force push。
- Shadow 结果：`AI Merge Shadow Static / Shadow static evidence validation (pull_request_target)` 在 PR 创建时 head 上成功，页面显示 `All checks have passed`、`1 successful check`，耗时 5 秒。
- 剩余风险：该证据只证明 sandbox 的静态 Shadow 门禁已运行，不证明生产自动合并就绪；GitHub App/OIDC、bot-fork publisher、防重放、Code Owner 审批和 merge queue final-SHA 重验仍未完成；sandbox `main` 仍未保护。
- 最终 head 口径：本段所在文档提交会产生新的 PR head，精确 SHA 和其 Shadow check 必须在 push 后从 GitHub 再次核验，不能把 PR 创建时 head 冒充最终 head。
