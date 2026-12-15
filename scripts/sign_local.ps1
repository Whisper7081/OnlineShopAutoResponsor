<#
.SYNOPSIS
    使用本机自签名代码签名证书为桌面端可执行文件签名（仅用于本机/开发自测，私钥不落盘不入库）。
.DESCRIPTION
    1) 若当前用户证书库（Cert:\CurrentUser\My）尚无 "CN=xianyu-custom-agent Local Dev" 代码签名证书，则自动创建；
    2) 可选将公钥导入当前用户「受信任的根证书颁发机构」与「受信任的发布者」（Windows 可能弹一次确认框）；
    3) 使用 SHA256 对目标目录内的 闲鱼客服助手.exe 与 resources\backend\backend.exe 签名并校验。
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts/sign_local.ps1
    powershell -ExecutionPolicy Bypass -File scripts/sign_local.ps1 -TargetDir "C:\path\to\win-unpacked"
#>
[CmdletBinding()]
param(
    [string]$TargetDir = '',
    [switch]$SkipTrustInstall
)

$ErrorActionPreference = 'Stop'
$subject = 'CN=xianyu-custom-agent Local Dev'

if (-not $TargetDir) {
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $TargetDir = Join-Path $repoRoot 'desktop\release\win-unpacked'
}

if (-not (Test-Path -LiteralPath $TargetDir)) {
    throw "未找到目标目录：$TargetDir"
}

$cert = Get-ChildItem -Path Cert:\CurrentUser\My -CodeSigningCert |
    Where-Object { $_.Subject -eq $subject -and $_.NotAfter -gt (Get-Date) } |
    Sort-Object NotAfter -Descending |
    Select-Object -First 1

if (-not $cert) {
    Write-Host "[sign-local] 创建新的本机自签名代码签名证书：$subject"
    $cert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject $subject `
        -FriendlyName 'xianyu-custom-agent Local Code Signing' `
        -CertStoreLocation 'Cert:\CurrentUser\My' `
        -HashAlgorithm SHA256 `
        -NotAfter (Get-Date).AddYears(5)
} else {
    Write-Host "[sign-local] 复用已有证书：$($cert.Thumbprint)"
}

if (-not $SkipTrustInstall) {
    $pubBytes = $cert.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert)
    $pubCert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(,$pubBytes)
    foreach ($storeName in @('Root', 'TrustedPublisher')) {
        $store = New-Object System.Security.Cryptography.X509Certificates.X509Store($storeName, 'CurrentUser')
        $store.Open('ReadWrite')
        try {
            $exists = $store.Certificates | Where-Object { $_.Thumbprint -eq $cert.Thumbprint }
            if (-not $exists) {
                Write-Host "[sign-local] 导入公钥到 CurrentUser\$storeName（如弹出 Windows 确认框请点「是」）…"
                $store.Add($pubCert)
            }
        } finally {
            $store.Close()
        }
    }
}

$targets = @(
    (Join-Path $TargetDir '闲鱼客服助手.exe'),
    (Join-Path $TargetDir 'resources\backend\backend.exe')
)

foreach ($file in $targets) {
    if (-not (Test-Path -LiteralPath $file)) {
        Write-Warning "[sign-local] 跳过不存在的文件：$file"
        continue
    }
    $sig = Set-AuthenticodeSignature -FilePath $file -Certificate $cert -HashAlgorithm SHA256
    $check = Get-AuthenticodeSignature -FilePath $file
    Write-Host ("[sign-local] {0} -> {1} ({2})" -f (Split-Path -Leaf $file), $check.Status, $sig.StatusMessage)
}
