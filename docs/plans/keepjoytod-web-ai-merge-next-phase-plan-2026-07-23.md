# KeepJoyTod/web AI Merge 下一阶段执行计划

日期：2026-07-23
状态：`proposed`；不授权 GitHub App、仓库、规则、secret、候选分支或自动合并的外部写入。

## 目标

将当前“本地候选/弃权与隔离验证基础”升级为可生产使用的闭环：对一次 `right -> left` 合并固定精确 `base / left / right`，生成受限 AI candidate 或 `abstain`，在无密钥隔离环境验证，并经 Code Owner 与 merge queue 的最终 SHA 重验后由人决定是否合入。

完成不等于“AI 自动合并所有冲突”。首期生产成功定义为：

1. 任一输入都可审计地产生 `candidate` 或 `abstain`，未知、敏感、高复杂度或验证失败一律停止。
2. AI、candidate writer、verifier 和 upstream gate 分离身份；AI 永不 approve、改 ruleset、推用户分支或默认分支。
3. 验证只接受 verifier 观察到的 result tree；最终只信任精确 `merge_group` SHA 的成功 gate。
4. R0 之外始终人工 Code Owner 决策；R0 也先经过回放、Shadow、双人批准和 kill switch 演练。

## 当前基线

`verified`：本地已有版本化三方契约、fail-closed policy/eligibility、legacy evidence adapter、fake-model seam、patch precheck、detached worktree verifier、无 shell/token command runner；本轮已通过 unit `56/56`、integration `13/13`、bundle `14/14`、security `4/4` 与 `py_compile`。

`verified`：目标仓库 PR #3 的 head 是 `839f39079c38b10f28faa12fe9f9769c47b14650`，保持 draft；其工作流仅是 trusted-base 静态 Git 检查，尚未进入 `main`，因此当前没有 check-run。

`unknown`：`main` 的实际 branch protection、required checks、merge queue 资格和管理员 bypass；公开 protection API 返回 `401`，不能将其解读为未配置。

## 依赖图

```text
人工 bootstrap 合入
        |
        v
后续 PR 的 Shadow check
        |
        +--> Part 1 Evidence v2 --+--> Part 3 真实模型 transport --+
        |                         |                              |
        +--> Part 2 隔离 runner --+--> Part 4 sandbox 编排 -------+--> Part 5 生产 Shadow
                                                                    |
                                                                    v
                                            Part 6 candidate PR --> Part 7 merge queue gate --> Part 8 R0 canary
```

## Part 0：Shadow Bootstrap 与治理冻结

范围：由仓库 owner 审阅并一次性合入 PR #3；随后用一个无害后续 PR 验证默认分支上的 `Shadow static evidence validation`。

关键产物：已进入 `main` 的只读静态 workflow；治理输入清单，包括真实 Code Owner/审批人数、required check 名称、候选仓库身份、App 范围、模型数据保留、on-call 和 kill switch 权限。

依赖：无。

验收：后续 PR 的新 check-run 使用默认分支 workflow，只有 `git diff --check`/路径清单；不 checkout 或执行 PR worktree；PR #3 的旧或缺失 check 不可作为验收证据。

推荐模型：`Luna`，工作固定为配置快照、check 状态整理和证据归档。

外部 owner action：合入 bootstrap；确认真实团队/用户、required check、管理员 bypass、候选仓库可见性和责任人。该项不能由代码替代。

## Part 1：Evidence v2 与合并意图证明

范围：把 legacy `analysis_only` bundle 升级为可候选的 collector，可信地绑定 B/L/R/tree、policy、`.gitattributes`、路径闭包、依赖上下文、intent 与 owner attestation；collector 负责 denylist/脱敏与可信 producer provenance。

关键产物：`ai_merge_platform/evidence_v2/`、版本化 manifest/attestation schema、fixture、篡改与 ref-drift 测试。

依赖：Part 0 的数据范围和 owner/intent 格式确认。

验收：multiple merge base、artifact 篡改、ref 漂移、partial scope、敏感路径、custom driver、缺少 owner intent 都只能 `abstain`；trusted consumer 能重算或验证精确 B/L/R 和 digest。

推荐模型：`Sol`，涉及跨模块证据契约、信任边界和 fail-closed 语义。

执行状态（2026-07-23）：`partially verified`。Slice 1 已新增 `ai_merge_platform/evidence_v2/` 的纯内存 trusted projection：严格校验 schema `2`、canonical manifest/intent digest、B/L/R、repo/policy、producer/run、非逃逸路径闭包和 eligibility 状态；安全完整输入可继续到 candidate eligibility，`partial`/`unknown` 仅产生 ineligible，结构或绑定异常拒绝。该 slice 不读取 Git/GitHub/文件系统/网络，不升级 legacy v1 adapter 的 `analysis_only` 约束，也不构成 collector、artifact provenance store 或 owner attestation 的完整实现。定向 Evidence v2 integration `4/4`、全量 integration `17/17`、security `4/4`、legacy bundle `14/14`、unit suite 与 `py_compile` 在本轮均通过。

Slice 2 已新增 `ai_merge_platform/evidence_v2/collector.py`：复用既有受控 `GitRepository`，读取 committed Git objects 以固定 B/L/R commit/tree、Git version 与 object format；唯一最佳 merge base、显式 base 等价与双方祖先关系、以及采集结束前的三方 ref 稳定性均 fail-closed。测试覆盖唯一 base、criss-cross、多 base、显式 base 和 ref 漂移；定向 `5/5`、全量 integration `22/22` 通过。该 collector 尚不导出源码/diff/artifact，不计算 dependency context/denylist，不产生 prompt，也不替代隔离 runner。

## Part 2：隔离 Runner 与真实 Makefile 验证矩阵

范围：为候选构建 default-deny egress、无 secret、最小挂载、固定镜像 digest、CPU/memory/time/output 限额的临时 runner；把 Makefile placeholder targets 逐个替换为已有 owner 的真实命令。

关键产物：runner profile、网络 allowlist、镜像/依赖镜像策略、每个 target 的 timeout/证据摘要、JUnit/SARIF 采集契约。

依赖：平台/SRE 提供隔离环境；目标团队确认 lint/unit/integration/semantic 的真实命令与服务 fake。

验收：候选只在同一 detached worktree 生命周期内运行；网络越权、secret 注入、超时、超输出、非零、SARIF high finding 都显式失败；不得在 GitHub-hosted runner 执行不可信 build。

推荐模型：`Terra`，以既有 verifier 为基础实现 runner adapter 与测试；网络/镜像策略由 SRE 审核。

## Part 3：内部模型 Transport 与最小数据面

范围：在既有 `ModelTransport` protocol 上实现内部 OpenAI-compatible/mTLS adapter；只允许 Evidence v2 筛选的脱敏内容和显式 intent 进入 prompt，固定 endpoint/TLS/header/重定向/预算，原始 prompt/response 零持久化。

关键产物：provider config schema、secret injection contract、transport adapter、请求/响应大小限制、结构化无源码审计记录、故障到 `abstain` 的测试。

依赖：Part 1；内部模型网关的 service identity、证书、数据保留和 namespace 策略。

验收：无效 attestation、非 allowlisted endpoint、TLS/认证失败、429/5xx/timeout、重复 JSON、超预算、prompt injection 都不生成 candidate；模型 job 不 checkout/执行 PR、candidate 或 artifact。

推荐模型：`Sol`，涉及凭据边界、网络安全与模型输入协议。

## Part 4：Sandbox GitHub 编排与 Candidate 状态机

范围：先在 sandbox repo 连接 `pull_request -> evidence -> proposal -> verify -> maintainer dispatch`；实现 artifact provenance、事件 schema、freshness、审计关联和 synthetic candidate 语义，不连接生产写入。

关键产物：GitHub event adapter、artifact handoff validator、candidate state machine、sandbox fixture、拒绝 fork/artifact/状态伪造的测试。

依赖：Part 1-3；sandbox repository 与只读 App 身份。

验收：fork PR 永不获得模型 secret 或 write token；任一 B/L/R/digest/producer mismatch、stale event、unknown conclusion 都无 candidate write；只保留 `candidate|abstain` artifact。

推荐模型：`Terra`，工作以明确接口和 GitHub fixture 为主；安全审查由 `Sol` 复核。

## Checkpoint A：端到端 Shadow 建议链

通过条件：sandbox 可重放一次低风险冲突，产出绑定 B/L/R 的 evidence、candidate 或 abstain、隔离验证报告；全程无上游写入、无生产/模型 secret 泄露、无默认允许网络。任何失败不得进入下一 Part。

## Part 5：专用候选仓库与人工触发 Candidate PR

范围：在批准的 `web-ai-merge-candidates` 或等价 bot fork 安装最小权限 App；仅 maintainer dispatch 且 verify success 时写 `ai-merge/*` synthetic branch/draft PR。上游身份保持只读。

关键产物：App permission manifest、ref-prefix guard、candidate writer、原 PR superseded gate、candidate/原 PR 关联审计和回滚/关闭状态机。

依赖：Checkpoint A；owner 创建候选仓库、安装 App、批准精确权限。

验收：candidate writer 只能写候选仓库；非法 ref、fork artifact、失败验证、未授权 dispatch 都不创建 ref/PR；candidate parent 是精确 left，diff 是 `left -> observed_result_tree`，并附 B/L/R、policy/evidence/candidate/verification digest。

推荐模型：`Sol`，涉及跨仓库写权限、候选 PR 语义和安全状态机。

## Part 6：Ruleset、Code Owner 与 Merge Queue 最终 SHA Gate

范围：在 sandbox 后由管理员配置 Code Owner review、required workflows、无 App/admin bypass；实现 `merge_group` 重采集/重验证和唯一 `ai-merge-gate`。

关键产物：queue event handler、final-SHA freshness binding、gate publisher、管理员 bypass hard-stop 审计与恢复双人批准流程。

依赖：Part 5；管理员确认 merge queue 支持、required check 名称与审批策略。

验收：queue SHA 变化、stale/missing artifact、`skipped`/`neutral`、未知 producer、审批过期、bypass 都不能得到 success；只有精确 `merge_group.head_sha` 的完整验证能发布 gate success。

推荐模型：`Sol`，最终合入正确性依赖高风险 GitHub 语义与治理配置。

## Part 7：历史回放、红队与 Shadow 指标

范围：只读回放历史合并/冲突，以人工 oracle 标注正确性；建设按风险/路径/语言分桶的 coverage、abstain、false-accept、回滚和成本指标，演练攻击与 hard-stop。

关键产物：脱敏 replay corpus、oracle rubric、red-team cases、指标定义、告警阈值、kill-switch/runbook。

依赖：Checkpoint A；历史数据访问与合规批准。

验收：覆盖 prompt injection、artifact tamper、路径逃逸、token/egress、queue shift 和 status spoof；报告 7/30 天指标。没有人工 oracle 不得声明“90% 正确率”。

推荐模型：`Sol`，需要安全评估、统计口径和生产风险判断；批量回放可由 `Luna` 执行。

## Part 8：Advisory 与 R0 Canary

范围：先长期 Shadow，再 advisory candidate PR；R0 只允许 policy 显式 allowlist 的低风险小文本变更，且仍由 Code Owner 合并。自动接受默认关闭。

关键产物：分桶 rollout、人工抽检、kill switch、回退 playbook、双人恢复审批记录。

依赖：Part 6-7；owner/SRE 正式生产批准。

验收：任一 hard stop 立即变为 `disabled`；R1+ 永远人工处理；R0 只能在样本/人工 oracle/回滚阈值/演练达标后开启，且不能直接推 `main`。

推荐模型：`Terra`，负责受控 rollout 实现与回归；最终上线审计由 `Sol` 完成。

## 外部输入与授权清单

在 Part 3、5、6、8 前，必须由 owner/SRE 分别批准：

1. 内部模型网关 endpoint、mTLS/service identity、可发送路径、零持久化和数据区域。
2. 隔离 runner、网络 allowlist、镜像/依赖镜像、资源限制和测试服务 fake。
3. 候选仓库 identity/可见性、GitHub App 安装范围及最小权限。
4. 真实 Code Owner、审批人数、required check、merge queue 与管理员 bypass 策略。
5. on-call、hard-stop 权限、恢复双人批准和审计保留期。

缺少任何一项时，系统应继续 `shadow` 或 `abstain`，不得扩大外部权限。

## 并行执行建议

Part 1 与 Part 2 可并行；Part 3 在 Part 1 契约冻结后开始；Part 4 可用 fake provider/runner 并行搭建 sandbox；Part 5-8 严格顺序执行。每个 Part 的首次实施使用独立 worktree 和显式文件 owner，主 Agent 负责接口契约、集成测试和外部写入前审批。

## 首个执行批次

在 owner 合入 PR #3 后，立即执行：

1. 创建无害后续 PR，验证 trusted-base Shadow check 的实际 check-run。
2. 冻结 Part 1 的 Evidence v2 JSON schema、owner intent 模板和 collector denylist 测试。
3. 由 SRE 提供 Part 2 隔离 runner contract；在它到位前不执行目标仓库 build/test。
