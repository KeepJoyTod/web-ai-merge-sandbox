# Playbook: AI 合并证据包

## AI 合并证据包审查流程

### Metadata

- scope: `project`
- status: `verified`
- tags: `review`, `git`, `playbook`, `verification`
- keywords: `ai_merge_bundle`, `merge bundle`, `manifest.json`, `intent.json`, `merge base`
- aliases: `合并证据包`, `分支合并审查`, `AI 合并分析`
- symptoms: `需要审查两个分支的变更但不能直接自动合并`, `需要固定提交 OID 和合并基线`
- modules: `docs/ai-merge-bundle.md`, `ai_merge_bundle`, `ai_merge_platform/evidence_v2`, `ai_merge_platform/candidates`, `git`
- task_type: `review`, `implementation`
- source_paths: `docs/ai-kb/task-playbooks/ai-merge-bundle.md`; `docs/ai-merge-bundle.md`; `ai_merge_platform/evidence_v2/artifact.py`; `ai_merge_platform/candidates/git_baseline.py`; `ai_merge_platform/candidates/service.py`; `tests/integration/test_evidence_v2_artifact.py`; `tests/integration/test_git_baseline.py`; `tests/unit/test_candidate_service.py`
- evidence: 2026-07-25 本轮已实现并测试 Evidence v2 committed-object 受控导出、intent/provenance 绑定、隔离 Git merge-tree baseline 和固定顺序 candidate selector；legacy 工具仍只生成审查证据，不自动修改或提交目标仓库。
- verification: `py -3.12 -m unittest discover -s tests -q`（137/137）；`py -3.12 -m unittest tests.unit.test_candidate_service -v`（6/6）；相关模块 `py_compile` 通过。
- expires_when: `ai_merge_bundle` / Evidence v2 的清单格式、命令接口、内容门禁或隔离边界变化时。

### 内容

固定左右提交和唯一最佳 merge base，先审查 `manifest.json` 与 `intent.json`，再读取两侧 diff 和必要快照。`preflight` 无文本冲突不能证明语义正确，候选合并仍需真实仓库验证和人工审批。

## 适用范围

用于把两个分支的合并输入整理成可审查证据包，辅助 AI 分析风险、冲突和候选合并策略。

## 核心原则

`verified`：根据本轮读取的 `docs/ai-merge-bundle.md`，`ai_merge_bundle` 的目标是生成审查证据包，不自动修改、合并、提交或上传目标仓库。

AI 不能把“Git 无文本冲突”宣称为“合并正确”。候选结果仍需要在真实目标仓库执行构建、测试、安全检查和人工审批。

## 输入准备

1. 固定 `left` 和 `right` 的完整 commit OID。
2. 计算唯一最佳 merge base。
3. 如存在多个最佳 merge base，应 fail-closed，不应强选其中一个。
4. 准备 `intent.json`，记录两侧目标、必须保留行为、必须改变行为、证据、未知项和验收检查。

## 推荐命令模板

```powershell
$repo = 'D:\path\to\repo'
$leftOid = (git -C $repo rev-parse --verify --end-of-options 'refs/heads/feature-a^{commit}').Trim()
$rightOid = (git -C $repo rev-parse --verify --end-of-options 'refs/heads/feature-b^{commit}').Trim()
$baseOids = @(git -C $repo merge-base --all $leftOid $rightOid)

if ($baseOids.Count -ne 1) {
    throw "需要且只能有一个最佳 merge base，实际为 $($baseOids.Count) 个"
}

$baseOid = $baseOids[0].Trim()

py -3.12 -m ai_merge_bundle `
  --repo $repo `
  --base $baseOid `
  --left $leftOid `
  --right $rightOid `
  --intent-file 'D:\path\to\merge-intent.json' `
  --output 'D:\path\to\ai-merge-bundle'
```

## AI 审查顺序

1. 先读 `manifest.json`，确认 OID、策略、范围、排除项、警告和 AI 弃权契约。
2. 读 `intent.json`，区分作者意图、约束和未知项。
3. 读 `diffs/left.patch` 与 `diffs/right.patch`，理解两侧相对 base 的变化。
4. 按需读 `snapshots/base`、`snapshots/left`、`snapshots/right`。
5. 读 `merge/preflight.txt`，但不能把 clean 当作语义正确。
6. 输出候选处理、风险、需要人工确认的问题和验证命令。

## 验收

真实合并前至少确认：

- 三个 OID 是预期提交。
- `exclusions`、`warnings`、`ai_contract` 已人工检查。
- artifact SHA-256 已按需复核。
- 包内不含组织机密。
- 目标仓库已执行必要测试、构建、安全检查和人工审批。

## Evidence v2 受控导出边界

`verified`（2026-07-24）：`ai_merge_platform.evidence_v2.artifact` 可从唯一最佳 merge base 和固定 B/L/R committed objects 生成内存制品。候选级 evidence 必须覆盖两侧全部 changed-path closure；窄路径选择直接 fail-closed，不能只靠 `partial` 标签约束下游。

导出只接受有界 UTF-8 文本，并同时执行以下门禁：

1. 敏感路径、版本化 denylist、secret 规则、binary/非 UTF-8、LFS pointer、symlink 和 submodule 均拒绝。
2. 读取相关 committed `.gitattributes`，发现自定义 `merge=<driver>` 时拒绝；仓库 helper 或 driver 不执行。
3. snapshot、attributes 和 patch 共用增量预算；Git patch 在 subprocess 输出层先受限，再进入内存制品。
4. manifest 绑定 B/L/R commit/tree、Git object format/version、完整路径闭包、每个 artifact 的 size/SHA-256 和整体 canonical `artifact_digest`。
5. 导出完成后重新解析调用者原始 refs；测试同时确认 source status、HEAD 和 refs 不变。

该导出层本身不证明依赖上下文、构建测试或生产可合并性；这些缺失必须在后续 eligibility 和 verifier 中导致 `abstain`。

## Evidence v2 意图与 provenance 绑定

`verified`（2026-07-24）：模型调用前必须重算实际 `EvidenceManifest` 和受控 artifact manifest 的 canonical digest，不能只比较两份调用方提供的 digest 字符串。

`IntentAttestation v2` 是不兼容旧 v1 的候选级契约，必须在同一份 attestation 中绑定：repository identity、artifact digest、producer/run、B/L/R、policy digest、intent digest、approval source、左右 owner ID/签署时间及 issued/expires。旧 attestation 不得复用于新的 artifact 或 producer run。

`ProposalContext` 的本地门禁顺序：

1. 重算 EvidenceManifest 和 artifact manifest digest，并校验 B/L/R、完整 path closure、Git object format/version、changed count 和 artifact integrity 结构。
2. 将 artifact/repository/producer/run/policy/intent 与 `IntentAttestation v2` 和可信控制面值逐项比较。
3. 校验 approval source、左右 owner 类型/身份/精确签署时间，以及 `issued_at <= attested_at <= now < expires_at`。
4. 任一 mismatch、过期、类型污染、ineligible 或 unresolved unknown 在 prompt/transport 前返回 `abstain`。

验证命令：`py -3.12 -m unittest discover -s tests -q`，意图绑定落地时 `113/113` 通过；当前加入并安全收紧 Git baseline 后全量 `131/131` 通过。生产环境仍需实现 GitHub CODEOWNERS 事件到 attestation v2 的可信签发、producer OIDC/签名和防重放存储。

## Git merge-tree deterministic baseline

`verified`（2026-07-24）：`ai_merge_platform.candidates.git_baseline` 从 Evidence v2 collector 取得唯一最佳 B/L/R 后，在临时 bare object database 执行固定三方 `merge-tree --write-tree`。source repository 的 objects 仅作为 read-only alternate，所有新 tree/blob 写入隔离 `GIT_OBJECT_DIRECTORY`；结果返回前重新解析调用者原始 refs。

安全解析与判定规则：

1. 使用 strategy=`ort`、空 repository config 和 `--messages -z --merge-base <B>`，只解析 Git 文档定义的 NUL records 和 stable conflict type；自由文本 message 不参与分类。
2. result tree 必须是完整 OID，并在临时对象库中由 `cat-file -t` 验证为 `tree`，再由非 connectivity-only `fsck` 验证可达对象存在性、内容和哈希；缺失或损坏的未改动 blob 也必须失败。
3. `exit=0` 只可对应完整 clean 结构；允许 `Auto-merging` 等 informational record，但不得出现 conflict record 或 unmerged stage。
4. `exit=1` 只有同时具备有效 result tree、完整 NUL 结构和至少一个 stable `CONFLICT (...)` record 才可归类为 conflicted；缺对象、错误对象类型、截断输出或 exit/status mismatch 均 fail-closed。
5. 每条 stable conflict record 保留独立的 type↔paths 关系，不从 stage 集合反推 logical conflict 映射；未知 stable type 直接 `abstain`。
6. stage/message path 按 NUL 边界做 strict UTF-8 解析并复用 portable repository path policy；非 UTF-8、drive-qualified、控制字符或其他非 portable path 直接 `abstain`。
7. 策略选项采用语义 allowlist；当前只授权 `diff-algorithm=histogram`，`ours`、`theirs` 等可丢弃一侧内容的选项直接拒绝。多个最佳 merge base、B/L/R 漂移和重复参数同样拒绝。

验证覆盖 clean informational record、content、modify/delete、rename/delete、逐 record 关系、缺失或损坏的 unchanged blob、未知 conflict type、Windows drive path、语义策略注入、重复确定性、source refs/status/objects 不变，以及上述异常路径。该 baseline 只是候选阶梯第一层；即使 clean，也不能替代 Makefile build/test/security/contract verification、Code Owner 审批和 merge queue final-SHA 重验。

## 固定顺序 Candidate selector

`verified`（2026-07-25）：`ai_merge_platform.candidates.service.select_candidate` 的公共输出是 `CandidateSelection`，它包装既有唯一的 patch `CandidateRecord`，并显式记录 candidate source、input tree、claimed result tree、source version digest、风险码和按时间顺序的 attempts。不要在 candidates 层创建第二个同名 `CandidateRecord`。

选择顺序和安全边界：

1. 先验证完整 `ProposalContext`；任何 Evidence/attestation/path closure/未知项/eligibility 门禁失败均生成绑定 B/L/R 与 digest 的 `abstain`，不调用 Git 或模型。
2. Git clean 只能在隔离 ODB 内导出 `left.tree -> result tree` 的 UTF-8 unified diff；该 diff 必须非空、通过既有 path closure precheck，并绑定 SHA-256 和 claimed tree。Git 基线、对象、patch 或 binding 异常是终态 `abstain`，不会降级为模型调用。
3. Git conflict 才记录 Mergiraf slot。当前 Mergiraf 固定为 `unavailable / mergiraf_disabled_legal`，因为 GPL-3.0 使用尚未得到法务批准；selector 不执行二进制或镜像。
4. 仅当 transport 被显式注入时复用既有 `model.propose`；模型 candidate 必须再次校验 B/L/R、evidence/intent/policy digest 和 patch closure。模型 abstain、异常、无 transport 或不一致都形成可审计终态 abstain。

任何 source 的 `clean`/`candidate` 仍不是 verification success；后续必须在同一隔离 worktree session 内应用 patch、重算 observed tree 并执行 Makefile checks。

## 剩余风险

- secret 扫描不能证明无业务机密。
- 包不含完整依赖图、运行环境、CI 结果或需求系统数据。
- 自定义 merge driver、LFS、submodule、partial clone 等场景需要按 `manifest.json` 和警告处理。
