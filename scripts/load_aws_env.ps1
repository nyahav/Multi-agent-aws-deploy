param(
    [string]$EnvFile = ".env"
)

$resolvedPath = $EnvFile
if (-not [System.IO.Path]::IsPathRooted($EnvFile)) {
    $resolvedPath = Join-Path (Split-Path -Parent $PSScriptRoot) $EnvFile
}

if (-not (Test-Path $resolvedPath)) {
    throw "Missing env file: $resolvedPath"
}

Get-Content $resolvedPath | ForEach-Object {
    $line = $_.Trim()
    if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith('#')) {
        return
    }

    $index = $line.IndexOf('=')
    if ($index -lt 0) {
        return
    }

    $name = $line.Substring(0, $index).Trim()
    $value = $line.Substring($index + 1).Trim()
    if ($value.StartsWith('"') -and $value.EndsWith('"')) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    if ($value.StartsWith("'") -and $value.EndsWith("'")) {
        $value = $value.Substring(1, $value.Length - 2)
    }

    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
}

$required = @(
    'AWS_REGION',
    'AWS_PROFILE',
    'AWS_ACCOUNT_ID',
    'EKS_CLUSTER_NAME',
    'EKS_NAMESPACE',
    'TF_STATE_BUCKET',
    'TF_LOCK_TABLE',
    'KNOWLEDGE_BASE_ID',
    'DATA_SOURCE_ID',
    'DATA_BUCKET',
    'FEEDBACK_BUCKET',
    'FLOW_ARN',
    'GUARDRAIL_ID',
    'LLM_MODEL_ID',
    'GRAFANA_ADMIN_USER',
    'GRAFANA_ADMIN_PASSWORD'
)

$missing = @()
foreach ($var in $required) {
    $value = [Environment]::GetEnvironmentVariable($var, 'Process')
    if ([string]::IsNullOrWhiteSpace($value) -or $value.StartsWith('your-') -or $value.StartsWith('your_') -or $value -eq 'replace-me' -or $value -eq 'change-me') {
        $missing += $var
    }
}

if ($missing.Count -gt 0) {
    throw "Missing or placeholder values: $($missing -join ', ')"
}

Write-Host "AWS environment loaded from $resolvedPath"
Write-Host "AWS_PROFILE=$([Environment]::GetEnvironmentVariable('AWS_PROFILE', 'Process'))"
Write-Host "AWS_REGION=$([Environment]::GetEnvironmentVariable('AWS_REGION', 'Process'))"
Write-Host "EKS_CLUSTER_NAME=$([Environment]::GetEnvironmentVariable('EKS_CLUSTER_NAME', 'Process'))"
