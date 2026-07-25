[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('secret-scan', 'test-unit', 'test-bundle', 'test-integration', 'verify')]
    [string] $Target = 'verify'
)

$pythonLauncher = Get-Command py -ErrorAction Stop
& $pythonLauncher.Source -3.12 (Join-Path $PSScriptRoot 'test_runner.py') $Target
exit $LASTEXITCODE
