# AI Merge Publisher Security Contract

## Status

`locally implemented; external identity and publishing unverified`（2026-07-25）。
本契约覆盖 `ai_merge_platform.github.publisher`、SQLite replay store、CODEOWNERS
bootstrap、Final-SHA 静态 workflow 与治理模板。当前没有创建 GitHub App、OIDC broker、
bot fork、secret、Ruleset 或 merge queue，也没有执行真实 candidate 写入。

## Trust boundaries and abuse cases

1. GitHub event、PR 内容、模型输出、artifact、调用方构造的 identity projection 和远端状态
   都是不可信输入。只有独立适配器完成 OIDC JWT 签名、issuer/audience/subject、时间和 workflow
   provenance 验证后，才能将最小 claims 投影传入本模块。
2. publisher 不能从 `identity_verified=true` 一类调用方布尔值获得信任；它必须把 claims 与
   版本化 `PublisherPolicy` 逐项比较。当前 Python 类型本身不是密码学证明。
3. 同一 `dispatch_id` 的重复请求、不同 digest 碰撞、过期请求和并发请求必须在任何外部写入
   前由耐久 replay store 原子拒绝。进程崩溃后的 `pending` 记录保持阻断，必须人工对账，不能
   自动释放后重写。
4. remote snapshot 必须在授权前重新读取并绑定 upstream base SHA、source PR/head SHA、bot
   fork identity 与目标 branch。目标 branch 或 draft PR 已存在时不得覆盖或复用。
5. 发布结果只接受精确 bot fork、parent commit、observed tree、draft branch、upstream base、
   title 和 `is_draft=true` 的最小 receipt。receipt 不一致会把 reservation 置为 terminal
   failure，禁止静默重试。

主要 abuse cases：伪造 OIDC claims、复用 dispatch、同 ID 换 payload、stale base/head、写错
仓库、覆盖已有 branch、把 draft 改成 ready、PR head 验证结果复用于 merge-group SHA、用同名
check 冒充受信 workflow，以及 App/admin bypass Ruleset。上述任一项保持 `abstain`/failure。

## OIDC and GitHub App boundary

- OIDC issuer 固定为组织批准的 GitHub Actions issuer；audience、subject、repository、workflow
  ref、workflow SHA、actor numeric ID、run ID/attempt、issued/expiry 必须精确 allowlist。
- JWT 拉取、JWKS 获取、签名算法/key rotation、nonce 和 token exchange 不在本地纯模块中实现；
  禁止自制 JWT 验签或只 decode 不验签。生产适配器须使用组织批准的身份 broker/library。
- 上游 App 权限目标：`contents: read`；仅在另行批准后允许 `pull requests: write` 创建 draft。
  上游禁止 `contents: write`、`checks: write`、`administration` 和 Ruleset bypass。
- candidate branch 的 contents write 只能安装在批准的专用 bot fork。GitHub App 的 contents
  write 不能天然按 ref prefix 限制，因此仍需 API ref-prefix guard、远端空目标检查和审计。
- 不把 App private key、installation token、OIDC token 或 broker credential 写入 plan、SQLite、
  report、日志、artifact 或模型上下文。

## Final SHA and human gate

`.github/workflows/ai-merge-final-sha.yml` 对 PR head 和 `merge_group.head_sha` 分开执行静态
对象/diff 校验。它当前没有调用 `ai_merge_platform.github.final_sha`，也没有读取 verification
receipt、执行 build/test/security/contract 或发布生产 gate，因此只能作为 advisory hygiene check。
`ai_merge_platform.github.final_sha` 是尚待受信 workflow 接线的纯判定层：只有 verification receipt
的 subject SHA、base SHA、check name、trusted producer 和 report digest 全部匹配当前事件时才返回
`ready`；PR head receipt 不能复用于 queue SHA。

该静态 workflow 即使合入默认分支也仍不是生产正确性 gate。治理模板将 Shadow/Final-SHA
Static 放入 `advisory_checks`，并保持 `required_checks=[]`；只有新增的生产 gate 同时验证精确
SHA receipt/report digest、固定真实 workflow ID 与 trusted integration ID、并覆盖 PR 和
`merge_group` 后，才可进入 Required Workflow/Ruleset。生产放行还必须同时启用：CODEOWNERS、
至少一名独立 owner 审批、dismiss stale reviews、last-push approval、无 bypass、禁止
force/delete，以及 merge queue 的 final-SHA 重验。

## Replay state

SQLite 表只保存 `dispatch_id`、request/result digest、pending/completed/failed、预留/过期/终止
epoch。它不保存 event payload、patch、源码、prompt、token 或 secret。`BEGIN IMMEDIATE` 保证
同一数据库文件上的并发预留只有一个 winner；生产多副本部署必须把同一作用域路由到共享、
高可用、具有唯一约束的数据库，不能让每个副本使用独立本地 SQLite。

## Deployment hard stops

以下字段在 `ai-merge-github-governance.template.json` 中仍为 disabled/unresolved，因此不得
执行真实设置或发布：bot fork identity、App installation ID/scope、OIDC audience/subject、
生产 gate workflow/check/integration identity、默认分支上的 required workflow ID、当前 GitHub
owner/计划是否支持 Required Workflow、独立第二名 Code Owner、Ruleset/merge queue owner
approval。模板不是 GitHub Rulesets API payload，不得直接提交到 API。

## Local verification

```powershell
py -3.12 -m unittest tests.unit.test_github_final_sha tests.unit.test_github_replay tests.unit.test_github_publisher -v
```

本轮需另外运行完整 `tools/test_runner.py verify`、Gitleaks 和 staged diff 检查。所有真实
GitHub identity、App 权限、fork write、Ruleset、Code Owner enforcement 与 merge queue 行为
仍标记为 `unverified`，直到获得精确外部变更批准并在 sandbox 故障注入验证。
