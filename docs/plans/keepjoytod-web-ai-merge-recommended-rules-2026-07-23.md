# KeepJoyTod/web AI Merge 推荐规则

## 适用范围

目标上游仓库：`KeepJoyTod/web`，默认分支：`main`。这是基于 2026-07-23 固定 commit 审计和用户已确认决策生成的推荐配置，不是已写入 GitHub 的配置。

## 推荐状态机

```text
disabled -> shadow -> advisory -> maintainer-triggered candidate
```

- 当前：`shadow`。
- Shadow 只生成 evidence、candidate/abstain artifact、验证报告和审计事件。
- Shadow 不写仓库、不创建 PR、不发布 Check、不进入 merge queue。
- 自动合并永远关闭；R1 及以上只允许 Code Owner 人工决定。

## 仓库与权限

| 身份 | 仓库 | 权限 |
| --- | --- | --- |
| evidence/proposal | `KeepJoyTod/web` | contents/metadata/pull request read；proposal 阶段才读取内部模型服务 |
| candidate writer | `KeepJoyTod/web-ai-merge-candidates`（推荐） | contents write，仅候选仓库；不持有生产 secret |
| upstream PR publisher | `KeepJoyTod/web` | pull request write，仅 maintainer 明确触发后启用 |
| queue verifier/gate | `KeepJoyTod/web` | contents read；Checks write 仅给受信任 gate job |

`contents: write` 不安装在上游仓库。分支前缀检查、审计和告警是第二层防护，不替代仓库隔离。

## 数据边界

允许：精确 B/L/R OID/tree、路径闭包、统计信息、脱敏 UTF-8 diff、意图 digest、policy digest、确定性 preflight 摘要。

禁止：`.env*`、`.github/**`、`scripts/**`、部署文件、SQL/migration、lockfile、二进制、CI 日志、runner metadata、PR/issue/commit 原文和未脱敏源码。

内部模型默认零公网出口、mTLS、无生产 secret、请求/响应不落盘。结构化审计保留 90 天，candidate/verification digest 保留 1 年。

## Makefile 入口

目标仓库现有 workflow 只证明以下 build 映射：

```make
build: build-back build-frontend build-frontend-admin

build-back:
\tcd back && bash ./mvnw -B -DskipTests compile

build-frontend:
\tcd frontend && npm ci && npm run build

build-frontend-admin:
\tcd frontend-admin && npm ci && npm run build

api-test-collect:
\tcd api_testcases && pip install -r requirements.txt && pytest --collect-only --tb=short
```

`lint`、独立 `type-check`、`unit-test`、`integration-test` 和 `semantic-check` 必须先实现并单独验证，不能用空 target 或 `pytest --collect-only` 伪造成功。

## 停止条件

- 24 小时合并回滚率大于 5%。
- 任意一例 AI 直接导致的 P0 事故。
- evidence、observed tree、required check 或 merge queue SHA 不一致。
- 未知发布者、过期审批、skipped/neutral/missing check。

触发后原子切换到 `disabled`，停止候选写入，废止旧验证结果，并由 Tech Lead 与 SRE on-call 双人复核恢复。
