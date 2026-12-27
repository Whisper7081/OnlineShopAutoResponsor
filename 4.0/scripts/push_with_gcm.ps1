<#
.SYNOPSIS
    使用 Windows 凭据管理器里的 GitHub 凭据推送当前仓库（跳过 git credential helper）。

.DESCRIPTION
    沙箱内 git 调用 credential helper 时必须经过 msys sh.exe，而沙箱禁止其创建管道，
    因此 push 会报 "could not read Username"。本脚本改为：
      1) 用 git-credential-manager.exe 从 Windows 凭据管理器读取已存储的 PAT；
      2) 通过 GIT_CONFIG_* 环境变量注入 http.extraHeader（Basic 认证）；
      3) 调用 git push。
    脚本本身不含任何密钥；token 只存在于凭据管理器与本进程内存中。

    前置条件：已用 `git-credential-manager store` 把 PAT 写入 Windows 凭据管理器，
    例如：
        $cred = @(
          'protocol=https'
          'host=github.com'
          'username=<GitHub 用户名>'
          'password=<PAT>'
        ) -join "`n"
        $cred | & "C:\Program Files\Git\mingw64\bin\git-credential-manager.exe" store

.PARAMETER Remote
    远端名，默认 origin。

.PARAMETER Branch
    要推送的分支，默认 main。

.PARAMETER GitHost
    凭据对应的主机，默认 github.com。

.PARAMETER Proxy
    可选：HTTP(S) 代理，如 http://127.0.0.1:7897。不传则使用仓库本地 git 配置。

.PARAMETER DryRun
    只做预演（git push --dry-run），不真正更新远端。

.PARAMETER Retries
    网络不稳定时的最大尝试次数，默认 3。

.EXAMPLE
    pwsh scripts/push_with_gcm.ps1
    pwsh scripts/push_with_gcm.ps1 -Proxy http://127.0.0.1:7897
#>
[CmdletBinding()]
param(
    [string]$Remote = 'origin',
    [string]$Branch = 'main',
    [string]$GitHost = 'github.com',
    [string]$Proxy = '',
    [switch]$DryRun,
    [ValidateRange(1, 10)]
    [int]$Retries = 3
)

# 注意：Windows PowerShell 5.1 下，原生程序的 stderr（如 git push 的进度输出）
# 经 2>&1 捕获后会变成 ErrorRecord；若 EAP=Stop 会误判为终止错误，故保持 Continue，
# 关键失败一律通过 $LASTEXITCODE 与显式 throw 判断。
$ErrorActionPreference = 'Continue'

function Find-Gcm {
    $cmd = Get-Command git-credential-manager.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        'C:\Program Files\Git\mingw64\bin\git-credential-manager.exe',
        (Join-Path $env:LOCALAPPDATA 'Programs\Git\mingw64\bin\git-credential-manager.exe')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    throw '未找到 git-credential-manager.exe，请先安装 Git for Windows。'
}

function Read-GitCredential {
    param([string]$GcmPath, [string]$HostName)

    # 用临时文件作为 stdin，避免 PowerShell 管道传给原生程序的编码问题
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('dsh-gcm-' + [guid]::NewGuid().ToString('N') + '.txt')
    $payload = @('protocol=https', "host=$HostName") -join "`n"
    try {
        Set-Content -LiteralPath $tmp -Value $payload -NoNewline -Encoding ascii
        $env:GCM_INTERACTIVE = 'never'
        $raw = cmd /c "`"$GcmPath`" get < `"$tmp`"" 2>&1
        $exit = $LASTEXITCODE
    }
    finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }

    if ($exit -ne 0 -or -not $raw) {
        throw "凭据管理器里没有 $HostName 的凭据。请先执行 git-credential-manager store 写入 PAT。"
    }

    $fields = @{}
    foreach ($line in $raw) {
        $text = "$line"
        $idx = $text.IndexOf('=')
        if ($idx -gt 0) {
            $fields[$text.Substring(0, $idx)] = $text.Substring($idx + 1)
        }
    }
    return $fields
}

$gcm = Find-Gcm
$fields = Read-GitCredential -GcmPath $gcm -HostName $GitHost

$user = $fields['username']
$secret = $fields['password']
if (-not $secret) { $secret = $fields['oauth_token'] }
if (-not $user) { $user = 'x-access-token' }
if (-not $secret) {
    throw '凭据里没有 password/oauth_token 字段，无法认证。请重新用 git-credential-manager store 写入。'
}

$basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("$user`:$secret"))
$secret = $null
$fields = $null

$env:GIT_TERMINAL_PROMPT = '0'
$env:GIT_CONFIG_COUNT = '1'
$env:GIT_CONFIG_KEY_0 = 'http.extraHeader'
$env:GIT_CONFIG_VALUE_0 = "Authorization: Basic $basic"

$gitArgs = @('push')
if ($Proxy) { $gitArgs += @('-c', "http.proxy=$Proxy") }
if ($DryRun) { $gitArgs += '--dry-run' }
$gitArgs += @($Remote, $Branch)

Write-Host "推送 $Remote/$Branch（凭据来自 Windows 凭据管理器，token 不落盘）"

for ($attempt = 1; $attempt -le $Retries; $attempt++) {
    $stopwatch = [Diagnostics.Stopwatch]::StartNew()
    $output = & git @gitArgs 2>&1
    $code = $LASTEXITCODE
    $elapsed = [math]::Round($stopwatch.Elapsed.TotalSeconds, 1)

    if ($code -eq 0) {
        Write-Host ("第 {0}/{1} 次: 成功，耗时 {2}s" -f $attempt, $Retries, $elapsed)
        $output | ForEach-Object { "  $_" }
        exit 0
    }

    Write-Host ("第 {0}/{1} 次: 失败 exit={2}，耗时 {3}s" -f $attempt, $Retries, $code, $elapsed)
    $output | Select-Object -Last 3 | ForEach-Object { "  $_" }
    if ($attempt -lt $Retries) { Start-Sleep -Seconds 2 }
}

throw "git push 失败（已尝试 $Retries 次）。网络不稳时可重试；认证失败请重新写入 PAT。"
