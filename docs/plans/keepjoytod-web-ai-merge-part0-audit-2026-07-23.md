# KeepJoyTod/web AI Merge Part 0 审计

日期：2026-07-23
状态：只读审计完成，等待仓库所有者治理确认
目标：`KeepJoyTod/web`，默认分支：`main`

## 审计边界

- `verified`：本次仅使用 GitHub REST、固定 commit 的 raw 内容和 `git ls-remote`。未 clone、checkout、执行仓库代码、调用写 API、读取 secret 或创建 GitHub 对象。
- `verified`：`main` 在审计时解析为 `05f660bcf5964ad4a3a21d351f647a5a8541bbf2`。所有下列文件读取均固定到该 commit。
- `unverified`：匿名 REST API 后续请求返回 `403 rate limit exceeded`；因此细化 branch protection、组织 ruleset、App 安装与 secret 配置不能由本审计断言。

## 当前事实

| 证据 | 观察 |
| --- | --- |
| `.github/workflows/deployment-check.yml` | 在 `pull_request(main)` 和 `push(main)` 运行；`permissions: contents: read`；运行 Compose config、部署 dry-run、`back` Maven compile、两个前端 `npm ci && npm run build`。 |
| `.github/workflows/nightly-test.yml` | 仅 schedule、dispatch、push(main)；API 测试仅执行 `pytest --collect-only`。 |
| `.nvmrc` | `22.20.0`。 |
| `frontend/package.json` | `build` 为 `vue-tsc -b && vite build`；存在 Playwright scripts，但当前读取的 PR workflow 未执行它们。 |
| `frontend-admin/package.json` | `build` 为 `vue-tsc --noEmit && vite build`。 |
| 标准 CODEOWNERS 路径 | 固定 commit 下 `CODEOWNERS`、`.github/CODEOWNERS`、`docs/CODEOWNERS` 均返回 raw `404`。 |

现有 Actions 使用 `actions/checkout@v4`、`actions/setup-java@v4`、`actions/setup-node@v4`、`actions/setup-python@v5` 等 tag，而不是完整 commit SHA。按生产 AI merge 计划，这不满足供应链固定要求，新增工作流和现有 required workflow 应逐步改为完整 SHA pin。

## 建议的候选验证表

下表来自固定 commit 的 workflow，均为 `unverified` 的实际执行结果，不能当作已通过 CI。

| 范围 | 无密钥隔离 runner 命令 | 能证明 | 不能证明 |
| --- | --- | --- | --- |
| backend | `cd back && bash ./mvnw -B -DskipTests compile` | Java 源码可编译 | 行为、数据库兼容、安全 |
| user frontend | `cd frontend && npm ci && npm run build` | 类型检查和 production build | 浏览器/API 交互 |
| admin frontend | `cd frontend-admin && npm ci && npm run build` | 类型检查和 production build | 管理端行为 |
| API testcases | `cd api_testcases && pip install -r requirements.txt && pytest --collect-only --tb=short` | 测试语法/导入 | API 行为、认证、数据库 |

候选 patch 在临时 detached worktree 内应用后，所有命令的 cwd 必须是该 worktree；不得在 source worktree、带 token runner 或模型 job 中运行。

## 数据与风险策略

推荐初始运行模式：`shadow`，最多 `advisory`；不得开启 `r0_canary` 自动接受。

模型允许输入仅限经 collector 校验后的 B/L/R OID/tree、路径统计、路径闭包内脱敏 UTF-8 diff/source、意图证明 digest、policy digest 和受控预检结果。模型禁止输入：`.env*`、`.github/**`、`scripts/**`、`docker-compose*.yml`、部署文档、SQL/migration、锁文件、二进制、CI log、runner metadata、PR/issue/commit 文本及未脱敏源码。该规则在 collector 中 fail-closed 执行，而不是依赖 prompt。

初始 R0 路径建议仅考虑 `frontend/src/components/**` 的小型文本修改；`back/**`、`frontend-admin/**`、router/store/lib/view、workflow/config/dependency/lockfile 与上述禁止路径全部拒绝自动候选。此项是 `inference`，须由 owner 批准后才可写入 policy。

## 需要所有者确认

请在侧边任务提供以下非敏感决策；不要粘贴 token、cookie 或密钥：

1. 模型供应商/网关的数据保留与区域合规要求，以及允许发送的代码路径范围。
2. 初始模式是否接受 `shadow`；是否允许完成验证后由 maintainer 手动创建 bot-fork draft candidate PR。
3. Code Owner 团队或个人映射，以及 AI candidate 至少需要的审批人数。
4. `main` 的 required workflow/check 清单、是否启用 merge queue、是否允许管理员或 App bypass。
5. GitHub App 是否可使用专用 bot fork；若可，确认仓库范围和最小权限（Contents read；仅 bot fork 内候选分支 write；Checks/PR comment 视批准范围）。
6. 上表中哪些验证命令是 required，哪些可忽略；E2E/API 需要的测试替身、网络和最大时限。
7. 安全/on-call 责任人、hard-stop 的响应 SLA、candidate artifact 与审计记录的保留期。

## 下一步

在上述项目确认前，只继续本地 fake GitHub adapter、policy 和 static workflow 测试，不对 `KeepJoyTod/web` 写入。确认后先在单独 sandbox repository 验证 fork PR、artifact tamper、stale SHA、`merge_group` 与 gate failure，再展示将写入目标仓库的精确 workflow/ruleset/App 权限变更并再次请求批准。
