[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$sourceRoot = [System.IO.Path]::GetFullPath('D:\Java\723\知识库')
$targetRoot = [System.IO.Path]::GetFullPath('D:\Java\723\代码合并')

function Assert-WithinRoot {
    param(
        [Parameter(Mandatory)] [string] $Path,
        [Parameter(Mandatory)] [string] $Root
    )

    $resolvedPath = [System.IO.Path]::GetFullPath($Path)
    $resolvedRoot = [System.IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
    if (-not $resolvedPath.StartsWith($resolvedRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Path escapes approved root: $resolvedPath"
    }
}

if (-not (Test-Path -LiteralPath $sourceRoot -PathType Container)) {
    throw "Source root is missing: $sourceRoot"
}
if (-not (Test-Path -LiteralPath $targetRoot -PathType Container)) {
    throw "Target root is missing: $targetRoot"
}

$relativeFiles = [System.Collections.Generic.List[string]]::new()

foreach ($package in @('ai_merge_bundle', 'ai_merge_platform')) {
    $packageRoot = Join-Path $sourceRoot $package
    Get-ChildItem -LiteralPath $packageRoot -Recurse -File -Filter '*.py' |
        Where-Object { $_.FullName -notmatch '[\\/]__pycache__[\\/]' } |
        ForEach-Object { $relativeFiles.Add([System.IO.Path]::GetRelativePath($sourceRoot, $_.FullName)) }
}

$testsRoot = Join-Path $sourceRoot 'tests'
Get-ChildItem -LiteralPath $testsRoot -Recurse -File -Filter '*.py' |
    Where-Object {
        $_.FullName -notmatch '[\\/]__pycache__[\\/]' -and
        $_.Name -notlike 'test_team_kb_*.py'
    } |
    ForEach-Object { $relativeFiles.Add([System.IO.Path]::GetRelativePath($sourceRoot, $_.FullName)) }

$documentFiles = @(
    'docs\ai-merge-bundle.md',
    'docs\contracts\ai-merge-candidate-writer-contract.md',
    'docs\contracts\ai-merge-default-deny-runner-contract.md',
    'docs\contracts\ai-merge-model-gateway-config-contract.md',
    'docs\contracts\ai-merge-shadow-handoff-contract.md',
    'docs\contracts\ai-merge-verification-report-contract.md',
    'docs\contracts\keepjoytod-web-ai-merge-policy.shadow.toml',
    'docs\decisions\ADR-001-ai-merge-keepjoytod-web.md',
    'docs\decisions\AI Merge 落地关键决策方案.md',
    'docs\plans\ai-code-merge-correctness-research-2026-07-23.md',
    'docs\plans\ai-merge-intent-bundle-2026-07-23.md',
    'docs\plans\github-actions-ai-merge-closed-loop-2026-07-23.md',
    'docs\plans\keepjoytod-web-ai-merge-execution-plan-2026-07-24.md',
    'docs\plans\keepjoytod-web-ai-merge-next-phase-plan-2026-07-23.md',
    'docs\plans\keepjoytod-web-ai-merge-part0-audit-2026-07-23.md',
    'docs\plans\keepjoytod-web-ai-merge-recommended-rules-2026-07-23.md',
    'docs\plans\keepjoytod-web-ai-merge-tooling-optimization-2026-07-24.md',
    'docs\plans\production-ai-merge-control-plane-2026-07-23.md',
    'docs\research\ai-assisted-code-merge-correctness-2026-07-23.md',
    'docs\research\ai-code-merge-tools-2026.md',
    'docs\research\ai-merge-tool-market-2026-07-24.md'
)
foreach ($relativePath in $documentFiles) {
    $relativeFiles.Add($relativePath)
}

$orderedFiles = @($relativeFiles | Sort-Object -Unique)
if ($orderedFiles.Count -ne 90) {
    throw "Unexpected migration file count: $($orderedFiles.Count); expected 90"
}

foreach ($relativePath in $orderedFiles) {
    $sourcePath = Join-Path $sourceRoot $relativePath
    $targetPath = Join-Path $targetRoot $relativePath
    Assert-WithinRoot -Path $sourcePath -Root $sourceRoot
    Assert-WithinRoot -Path $targetPath -Root $targetRoot
    if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
        throw "Source file is missing: $sourcePath"
    }
    if (Test-Path -LiteralPath $targetPath) {
        throw "Target already exists: $targetPath"
    }
}

foreach ($relativePath in $orderedFiles) {
    $sourcePath = Join-Path $sourceRoot $relativePath
    $targetPath = Join-Path $targetRoot $relativePath
    $targetDirectory = Split-Path -Parent $targetPath
    if (-not (Test-Path -LiteralPath $targetDirectory -PathType Container)) {
        New-Item -ItemType Directory -Path $targetDirectory | Out-Null
    }
    Move-Item -LiteralPath $sourcePath -Destination $targetPath
}

[pscustomobject]@{
    status = 'migrated'
    source_root = $sourceRoot
    target_root = $targetRoot
    files_moved = $orderedFiles.Count
} | ConvertTo-Json
