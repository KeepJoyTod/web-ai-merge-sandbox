# AI Merge 落地关键决策方案

> 应用背景：在保障AI合并代码正确率的前提下，构建端到端全流程AI工作流。
> 文档用途：作为AI Merge系统落地的核心配置规范与策略指引。

---

## 1. 初始模式与扩展能力

- **决策方案**：初始设为 **shadow 模式**（静默分析，不实际写入代码库），后续允许 **maintainer 手动触发 bot-fork draft candidate PR**。
- **实施细节**：
  - **阶段一**：Shadow 模式运行 2~4 周，积累冲突解决数据，评估正确率，调优模型。
  - **阶段二**：正确率稳定超过 90% 后，开放 advisory 及 maintainer 通过 comment 命令（如 `/ai-merge-candidate [source-branch]`）触发候选 PR。
  - **分支规范**：Bot 将合并结果写入专用 bot fork（或独立候选仓库）的 `bot-merge/YYYYMMDD-<sha>-<timestamp>` 分支，并向上游创建 draft PR；PR 正文自带冲突分析和验证结果摘要。
- **权限控制**：仅 maintainer 及以上角色可触发，避免噪声与未授权操作。

---

## 2. 模型路径范围、数据保留与区域合规

- **路径范围**：采用白名单机制，仅允许发送 `src/`、`lib/`、`internal/` 等业务代码目录。通过 `.ai-ignore` 文件排除含密钥、PII、核心算法的目录。
- **数据保留**：
  - 模型请求日志保留 7 天用于调试。
  - 请求体内容在 CI 落盘后立即删除（内存处理优先）。
  - 若使用第三方 LLM API，必须签署 **零数据保留** 条款。
- **区域合规**：
  - **首选**：自部署开源模型（如 DeepSeek-Coder、CodeLlama）于内部 Kubernetes 集群，确保数据不出网。
  - **备选**：若使用云端 API，选择与团队所在地一致的数据中心，并签署 DPA。

---

## 3. Code Owner 映射、审批人数、Required Checks & Merge Queue

- **Code Owner 映射**：自动读取 `.github/CODEOWNERS`，AI Merge Bot 在创建 PR 时自动添加对应文件路径的 Code Owner 为 reviewer。
- **审批人数**：
  - 低复杂度冲突（AI 置信度≥95% 且冲突行数≤10）：**1 名 code owner**。
  - 高复杂度冲突：**2 名 code owner**。
- **Required Checks**：
  - `build` / `test` / `lint` / `type-check` 全量必过。
  - `ai-merge-verdict`（自定义检查：含语义 diff、静态分析结果）必过。
  - E2E 测试仅对涉及核心模块的合并设为 required。
- **Merge Queue**：**启用**。AI 生成的合并 commit 入队，等待 required checks 全部通过后自动合并，保障 main 分支稳定性。
- **App/Admin Bypass**：
  - App 严禁绕过 required checks。
  - Admin 预留紧急 bypass 权限，但操作必须记录至审计日志并通知安全团队。

---

## 4. 必须通过的验证命令及 E2E/API 测试要求

- **必须通过的验证命令**（顺序执行）：
  1. `make lint && make type-check`
  2. `make build`
  3. `make unit-test`（增量 + 受影响模块）
  4. `make integration-test`
  5. `ai-merge-semantic-check`（对比合并前后关键 API 签名与数据流）
- **E2E/API 测试替身**：使用 wiremock / mountebank 为外部服务提供 stub；内网服务通过 `docker-compose` 或 `kind` 集群降级到接口 mock。
- **网络与超时要求**：
  - 测试容器仅允许访问内部镜像仓库与 mock service registry，**严格限制出站公网**（白名单 CDN/包管理）。
  - **超时阈值**：单 E2E 测试 15 分钟，整体 suite 上限 1 小时。超时即判失败并中止队列后续验证。

---

## 5. GitHub App 权限与 Bot Fork 策略

- **决策更新**：此前“禁止 fork、Bot 直接写主仓库 `bot-merge/*` 分支”的方案已废止。现行决策以 [ADR-001](ADR-001-ai-merge-keepjoytod-web.md) 为准：使用专用 bot fork 或独立候选仓库，上游仓库不向 candidate writer 授予 `Repository contents: write`。
- **Bot Fork 策略**：候选分支只写入专用 bot fork（推荐候选仓库名为 `KeepJoyTod/web-ai-merge-candidates`，实际名称和可见性由 owner 确认）；只有 maintainer 显式触发且验证通过后，才允许向上游创建 draft candidate PR。
- **GitHub App 最小权限范围**：
  | 安装范围 | Permission | Level | 用途 |
  | -------- | ---------- | ----- | ---- |
  | 专用 bot fork / 候选仓库 | Repository contents | Write | 创建/更新候选分支 |
  | 上游 `KeepJoyTod/web` | Repository contents | Read | 读取固定提交和合并上下文 |
  | 上游 `KeepJoyTod/web` | Pull requests | Write | 创建/更新 draft PR、添加 reviewer；仅在进入 candidate 阶段后启用 |
  | 上游 `KeepJoyTod/web` | Checks / Commit statuses | Write | 由独立可信 gate/check 发布者提交验证结果；不授予模型或 verifier |
  | 全部安装范围 | Metadata | Read | 读取仓库基本信息 |
  | 全部安装范围 | Administration | None | 避免越权 |
- **安全基线**：模型、候选写入器、验证器和 gate 身份分离；上游默认分支不向 AI/model/candidate writer 授予写入或审批权。

---

## 6. Hard-stop 责任人、响应 SLA 与审计 Artifact 保留期

- **Hard-stop 责任人**：
  - **Tech Lead**（决策是否关闭 bot）与 **SRE on-call**（执行熔断）共同担当。
  - **触发条件**：24 小时内合并回滚率 > 5%，或出现 1 例由 AI 合并直接导致的 P0 生产事故。
- **响应 SLA**：
  | 级别 | 定义                              | 响应时间     | 恢复时间                 |
  | ---- | --------------------------------- | ------------ | ------------------------ |
  | P0   | 生产故障，影响用户                | 15 min       | 30 min（回滚或关闭 bot） |
  | P1   | 主要功能阻塞（main 分支构建失败） | 30 min       | 2 h                      |
  | P2   | 噪声过多（频繁误报、非预期 PR）   | 2 h          | 8 h                      |
  | P3   | 反馈优化                          | 下一个工作日 | -                        |
- **审计 Artifact 保留期**：
  - **运行日志**（模型调用、决策、验证结果）：保留 **90 天**（用于审计与根因分析）。
  - **原始 Prompt & Response**：保留 **30 天**后删除（合规与存储成本平衡）。
  - **合并后仓库 snapshot**（tag/archive）：保留 **1 年**（用于回归 Benchmark）。
