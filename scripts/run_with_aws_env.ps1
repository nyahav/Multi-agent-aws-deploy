param(
    [string]$EnvFile = ".env",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CommandArgs
)

$rootDir = Split-Path -Parent $PSScriptRoot
$resolvedEnv = $EnvFile
if (-not [System.IO.Path]::IsPathRooted($resolvedEnv)) {
    $resolvedEnv = Join-Path $rootDir $resolvedEnv
}

if (-not (Test-Path $resolvedEnv)) {
    throw "Missing env file: $resolvedEnv"
}

. (Join-Path $PSScriptRoot "load_aws_env.ps1") -EnvFile $resolvedEnv

if ($CommandArgs -and $CommandArgs.Count -gt 0) {
    & $CommandArgs[0] @($CommandArgs | Select-Object -Skip 1)
    exit $LASTEXITCODE
}

Write-Host "AWS environment loaded. Starting an interactive shell."
pwsh
