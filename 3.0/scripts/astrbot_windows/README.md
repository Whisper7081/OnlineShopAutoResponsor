# Windows 启动器构建 · Windows launcher build

[用户指南](../../astrbot_plugin_xianyu_shop/README.md) · [User guide](../../astrbot_plugin_xianyu_shop/README.en.md) · [第三方许可 / Third-party notices](NOTICE.md)

## 构建公开的联网安装包 · Build the online installer

在 Windows x64 上使用 Python 3.12、系统 .NET Framework 4 的 C# 编译器和 PowerShell。从源码树的 `3.0` 运行。每次构建使用全新输出目录。所需的三个文件来自 [uv 0.12.19](https://github.com/astral-sh/uv/releases/tag/0.12.19) 和该版本源码中的许可证。脚本逐个校验 SHA-256。

Run in `3.0` on Windows x64 with Python 3.12, the .NET Framework 4 C# compiler and PowerShell. Choose a fresh output directory for each build. The script verifies the SHA-256 of the official [uv 0.12.19](https://github.com/astral-sh/uv/releases/tag/0.12.19) executable and both license texts.

```powershell
$build = Join-Path $env:TEMP ("astrbot-" + [Guid]::NewGuid().ToString('N'))
$tools = New-Item -ItemType Directory -Path (Join-Path $build 'uv') -Force
$archive = Join-Path $build 'uv.zip'
Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/download/0.12.19/uv-x86_64-pc-windows-msvc.zip' -OutFile $archive
if ((Get-FileHash $archive).Hash -ne '6dbb02d79e419522f1c500f0adb1cddcff0cda7d59b0d66ea7f5e3b4a1b2f5f0') { throw 'Unexpected uv archive' }
Expand-Archive -LiteralPath $archive -DestinationPath $tools.FullName
foreach ($name in @('LICENSE-MIT', 'LICENSE-APACHE')) {
    Invoke-WebRequest "https://raw.githubusercontent.com/astral-sh/uv/0.12.19/$name" -OutFile (Join-Path $tools.FullName $name)
}
python -B scripts/package_astrbot_windows.py --uv-dir $tools.FullName --output $build
Get-ChildItem $build -Filter 'backend-*.zip*'
```

公开包只带启动器、插件、文档、uv 和锁定的依赖清单。首次启动时，`Installer.cs` 创建宿主及 SDK 虚拟环境，按 `host.txt` 与 `sdk.txt` 的版本和哈希安装。`bootstrap.py` 校验内置插件，首次在 `data/plugins/` 安装，保留已有插件目录。重新生成清单时，在每个干净环境分别用 `uv pip freeze --python <python>` 导出版本到临时文件，再运行 `uv pip compile --python <python> --generate-hashes --no-header --no-annotate -o <output.txt> <input.in>`。先复核两份差异，再进行全新安装验证。

The online package ships the launcher, plugin, docs, uv and dependency locks. On first use, `Installer.cs` creates separate host and SDK environments and installs the pinned versions with hash checks. `bootstrap.py` verifies the embedded archive, installs the plugin under `data/plugins/` once and preserves existing plugin files. To update each lock, export a clean environment with `uv pip freeze --python <python>` into a temporary input file, then run `uv pip compile --python <python> --generate-hashes --no-header --no-annotate -o <output.txt> <input.in>`. Review both diffs and repeat the clean installation test.

## 验收 · Smoke test

在新的临时目录解压成品。在 `backend` 内依次执行下面命令。确认第二次初始化保留插件，正常启动后查看本机 6185 的 WebUI 和插件列表，再按用户指南走一轮 `mock`。使用 Ctrl+C 停机。不要发布运行后的目录。

Extract the ZIP into a fresh test directory. Run the following in `backend`. Check that the second initialization preserves the plugin, visit the dashboard on local port 6185, check the plugin list and follow the mock walkthrough. Stop with Ctrl+C. Never distribute an initialized directory.

```powershell
.\backend.exe --check
.\backend.exe --init-only
.\backend.exe --init-only
.\backend.exe
```

## 本机离线备份 · Local offline backup

省略 `--uv-dir` 可以从本机 uv 管理的 x64 Python 3.12 和 3.11 生成含运行环境的 `-offline.zip` 备份。保留在本机。重新分发前应先核对 [第三方许可](NOTICE.md)。不要把配置、数据或凭据放入构建目录。

Omit `--uv-dir` to build a local `-offline.zip` backup from uv-managed x64 Python 3.12 and 3.11 installations. Keep this copy local and review [third-party terms](NOTICE.md) before any redistribution. Keep configuration, data and credentials outside the build directory.
