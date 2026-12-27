<#
.SYNOPSIS
    使用 PyInstaller 将 Python 后端打包为独立可执行的 backend.exe（--onedir，启动快、无每次解压开销）。
.DESCRIPTION
    输出目录：service/dist/backend/（内含 backend.exe 与 _internal/）。
    由 Electron 打包流程作为 extraResources 打进安装包。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$serviceDir = Split-Path -Parent $PSScriptRoot
Push-Location $serviceDir
try {
    Write-Host '[build-backend] 同步 build 依赖组、xianyu 与 dashboard（P3 看板抓取）依赖…'
    uv sync --group build --extra xianyu --extra dashboard
    if ($LASTEXITCODE -ne 0) { throw 'uv sync 失败' }

    Write-Host '[build-backend] 运行 PyInstaller 打包 backend.exe…'
    uv run --group build --extra xianyu --extra dashboard pyinstaller `
        --noconfirm `
        --clean `
        --onedir `
        --console `
        --name backend `
        --paths . `
        --collect-submodules pyxianyu `
        --collect-all playwright `
        --hidden-import main `
        --hidden-import uvicorn.logging `
        --hidden-import uvicorn.loops `
        --hidden-import uvicorn.loops.auto `
        --hidden-import uvicorn.protocols `
        --hidden-import uvicorn.protocols.http `
        --hidden-import uvicorn.protocols.http.auto `
        --hidden-import uvicorn.protocols.http.h11_impl `
        --hidden-import uvicorn.protocols.websockets `
        --hidden-import uvicorn.protocols.websockets.auto `
        --hidden-import uvicorn.protocols.websockets.websockets_impl `
        --hidden-import uvicorn.lifespan `
        --hidden-import uvicorn.lifespan.on `
        desktop_entry.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 打包失败' }

    $exe = Join-Path $serviceDir 'dist\backend\backend.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "未找到产物：$exe"
    }
    Write-Host "[build-backend] 完成：$exe"
}
finally {
    Pop-Location
}
