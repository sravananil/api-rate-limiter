$ErrorActionPreference = 'Stop'
$secretDirectory = Join-Path (Split-Path -Parent $PSScriptRoot) 'secrets'
if (Test-Path -LiteralPath $secretDirectory) {
    $existing = Get-ChildItem -LiteralPath $secretDirectory -File
    if (@($existing).Count -gt 0) {
        throw 'Secret files already exist. Refusing to overwrite them.'
    }
}
New-Item -ItemType Directory -Path $secretDirectory -Force | Out-Null

function New-UrlSafeSecret {
    $bytes = New-Object byte[] 48
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }

    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

$secretFiles = @(
    'postgres_admin_password.txt',
    'postgres_app_password.txt',
    'postgres_migration_password.txt',
    'redis_password.txt',
    'admin_reset_token.txt'
)

foreach ($fileName in $secretFiles) {
    $path = Join-Path $secretDirectory $fileName
    Set-Content -LiteralPath $path -Value (New-UrlSafeSecret) -Encoding Ascii -NoNewline
}

Write-Output 'Generated local secret files. Keep the secrets directory private and untracked.'
