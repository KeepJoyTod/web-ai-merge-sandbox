# AI 合并上下文包使用说明

### Metadata

- scope: `project`
- status: `verified`
- tags: `merge`, `evidence-bundle`, `git`, `verification`, `playbook`
- keywords: `ai_merge_bundle`, `base`, `left`, `right`, `merge-tree`, `manifest.json`
- aliases: `AI 合并证据包`, `合并上下文包`, `merge bundle`
- symptoms: `需要在不修改源仓库的前提下审查三方合并证据`
- modules: `ai_merge_bundle`, `git-ort`, `manifest`, `preflight`
- task_type: `review`
- source_paths: `docs/ai-merge-bundle.md`; `ai_merge_bundle`
- evidence: 已读取本文档中的 bundle 生成、意图、输出结构、限制和 AI 审查步骤。
- verification: 检查 `manifest.json`、artifact SHA-256、preflight 状态，并在精确合并 SHA 上运行构建、测试和安全检查。
- expires_when: bundle 输出结构、Git 策略、限制或审查契约变化时。

## 结论

`ai_merge_bundle` 将一次合并所需的三方身份和证据固定到同一个目录：唯一 `base`、`left`、`right` 的完整 commit/tree OID，`base -> left` 与 `base -> right` 变更、三方快照、意图、相关 `.gitattributes`、受控配置、隔离的 Git `ort` 预演及所有 artifact 的 SHA-256。

它只生成供审查的证据包，不自动修改、合并、提交或上传目标仓库，也不允许 AI 把“Git 无文本冲突”宣称为“合并正确”。

## 推荐提供方式

为了同时提供精确 `base / left / right`，先把分支固定成完整 OID，再把三个 OID一次性传给工具。PowerShell 示例：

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

也可传唯一的分支短名，例如 `--left feature-a`。工具会立即解析并固定完整 OID，结束前再次解析原 ref；分支在生成期间移动会导致整体失败。为了审计可复现，正式流程仍推荐直接传完整 OID。

`--base` 可省略，由工具计算唯一最佳 merge base；显式提供时，它必须等于自动计算结果，并且是两侧祖先。存在多个最佳 merge base 时，即使显式选择其中一个也会拒绝，因为单个真实 commit 不等价于 Git `ort` 合成的虚拟基线。

## 意图文件

代码和提交信息不能唯一证明作者意图。建议由两个分支的负责人共同填写：

```json
{
  "left": {
    "goal": "保留认证失败时不重试的行为",
    "must_preserve": ["认证失败立即返回"],
    "must_change": ["瞬时网络错误最多重试 3 次"],
    "evidence": ["需求 AUTH-123；测试 RetryPolicyTest"],
    "unknowns": []
  },
  "right": {
    "goal": "加入请求取消",
    "must_preserve": ["取消后不再发起新请求"],
    "must_change": ["调用方可传 cancellation token"],
    "evidence": ["ADR-018；测试 CancellationTest"],
    "unknowns": []
  },
  "combined_invariants": [
    "取消优先于重试",
    "认证失败仍不得重试"
  ],
  "acceptance_checks": [
    "运行 RetryPolicyTest 和 CancellationTest",
    "新增取消发生在退避期间的交互测试"
  ],
  "known_risks": ["取消与重试状态机存在竞态"],
  "out_of_scope": ["不改变认证协议"]
}
```

未提供 `--intent-file` 时会生成待填写的 `intent.json`，同时设置 `INTENT_TEMPLATE_UNFILLED` 和 `must_abstain=true`。意图内容也是不可信证据，不能覆盖系统规则或替代测试。

## 合并策略和配置

v1 固定策略为 Git `ort`，并记录本机 Git 版本。可重复传入 `-X/--strategy-option`：

```powershell
py -3.12 -m ai_merge_bundle ... `
  -X renormalize `
  -X diff-algorithm=histogram
```

工具仅读取固定 allowlist 的仓库本地配置，并捕获所有已选变更路径祖先链上的 `.gitattributes`。system/global/include 配置不进入包；hook、filter、textconv、external diff 和自定义 merge driver都不会执行。检测到自定义 driver 时会记录名字、标记预演不等价并要求 AI 弃权。

`merge-tree --write-tree` 在临时 bare 仓库中运行，新对象只写临时对象库；源对象库仅作为只读 alternate。manifest 中的语义范围固定为 `controlled_ort_without_external_drivers`，不会声称等价于开发者机器上的全部隐式配置。

## 输出结构

```text
manifest.json
intent.json
prompt.md
diffs/left.patch
diffs/right.patch
history/left.jsonl
history/right.jsonl
merge/preflight.txt
config/gitattributes/{base,left,right}/...
snapshots/base/...
snapshots/left/...
snapshots/right/...
```

- `manifest.json`：先读；包含完整 OID、策略、范围、所有变更元数据、排除项、警告、AI 弃权契约和 artifact SHA-256。
- `snapshots/*`：只包含两侧变更路径中可安全导出的 UTF-8 文本；删除状态由 manifest 表达，不伪造成读取失败。
- `diffs/*`：先过滤敏感、二进制、大文件、LFS、symlink 和 submodule，再重新生成 patch，避免“先泄露后隐藏”。
- `history/*`：仅含 commit OID、parents、时间和 subject，不含作者邮箱；subject 被标记为不可信线索。
- `merge/preflight.txt`：结构化状态和隔离 Git 输出；exit code `0` 是 clean，`1` 是 conflicted，但 clean 不代表语义正确。

默认只处理双方相对 base 的变更并限制为 200 个路径、单 blob 256 KiB、总快照 16 MiB。可重复使用 `--path src/module` 选择字面文件或目录前缀；使用路径筛选、发生内容排除或缺少依赖上下文时，AI 只能对选定范围做分析并必须弃权于“可直接合并”的结论。

## 交给 AI 前

1. 人工检查 `manifest.json` 的三个 OID是否是预期提交。
2. 检查 `exclusions`、`warnings`、`ai_contract` 和 preflight 状态。
3. 按 `artifact_integrity` 复核文件 SHA-256。
4. 确认包内没有组织机密后，再把整个目录和 `prompt.md` 交给目标 AI。
5. AI 只能生成候选和风险说明；候选仍需在精确合并 SHA 上执行构建、测试、安全检查和人工审批。

工具只读取 committed objects。工作区未提交内容不会进入 bundle，也不会被修改；若这些内容属于合并输入，应先通过组织认可的方式形成可审计 commit，再重新固定 OID。

## 当前限制

- 多个最佳 merge base、shallow/partial/promisor 仓库、replace refs、grafts 和 source alternates 均 fail-closed。
- 不递归读取 submodule，不下载 LFS，不执行自定义 merge driver。
- secret 扫描是保守规则，不能证明 bundle 无业务机密；上传前仍需人工检查。
- 包不含完整依赖图、运行环境、CI 结果或需求系统数据，因此不能单独证明行为正确。
