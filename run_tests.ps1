param(
    [string]$Cases = "config\test_cases.csv",
    [int]$Baud = 19200,
    [switch]$DryRun,
    [string]$RefDir = "",
    [string]$Java = ""
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$pyCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pyCmd = @("py", "-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pyCmd = @("python")
} else {
    Write-Error "Python not found. Install Python 3.10+ or add py/python to PATH."
    exit 2
}

$argsList = @("lin_uds_runner.py", "--cases", $Cases, "--baud", $Baud)
if ($DryRun) { $argsList += "--dry-run" }
if ($RefDir) { $argsList += @("--ref-dir", $RefDir) }
if ($Java)   { $argsList += @("--java", $Java) }

Write-Host "Running LIN UDS tests from '$Cases' (baud=$Baud)..." -ForegroundColor Cyan
if ($pyCmd.Count -eq 2) {
    & $pyCmd[0] $pyCmd[1] @argsList
} else {
    & $pyCmd[0] @argsList
}
exit $LASTEXITCODE
