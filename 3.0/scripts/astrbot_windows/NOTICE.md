# Windows 版许可与源码 · Windows licenses and source code

## 简体中文

本项目的启动器、启动脚本与闲鱼插件沿用仓库的 MIT 许可，见程序目录内的 `LICENSE`。对应源码位于[项目仓库](https://github.com/Whisper7081/OnlineShopAutoResponsor)的 `3.0/scripts/astrbot_windows/` 和 `3.0/astrbot_plugin_xianyu_shop/`。请使用下载版本对应的标签或提交。

在线安装包随附 uv，首次安装时联网获取 Python 及依赖。预装版直接使用本地运行环境。下表列出主要组件的上游源码和许可，第三方组件各自保留原许可。所有相对路径均从 `backend.exe` 所在目录算起。

安装后，可在 `runtime/Lib/site-packages/` 和 `sdk/Lib/site-packages/` 下的各个 `*.dist-info/METADATA` 文件中核对实际版本。随依赖提供的许可文本通常位于相应的 `licenses/` 或 `LICENSE` 文件中。使用独立的 Python 安装时，解释器许可在其安装目录的 `LICENSE.txt` 中。

如需再次发布已安装的运行环境，请核对各依赖的再分发条件，保留版权与许可声明，并为适用的组件提供对应源码和构建说明。请勿打包运行产生的配置、密钥或聊天记录。

## English

The launcher, bootstrap script and Xianyu plugin use this repository's MIT license. See `LICENSE` in the application directory. The [project repository](https://github.com/Whisper7081/OnlineShopAutoResponsor) contains their source in `3.0/scripts/astrbot_windows/` and `3.0/astrbot_plugin_xianyu_shop/`. Check out the tag or commit matching your download.

The online installer includes uv and downloads Python and dependencies during initial setup. A preinstalled build uses local runtimes. The table below identifies the main upstream components, which retain their respective licenses. Paths are relative to the directory containing `backend.exe`.

After setup, check each `*.dist-info/METADATA` under `runtime/Lib/site-packages/` and `sdk/Lib/site-packages/` for the installed version. Package license texts, when supplied, are usually in the corresponding `licenses/` directory or `LICENSE` file. A separate Python installation provides `LICENSE.txt` in its installation directory.

Before redistributing an installed environment, review each dependency's terms, retain copyright and license notices and provide corresponding source and build instructions where required. Exclude runtime settings, secrets and chat history.

## 主要组件 · Selected components

| 组件 · Component | 许可或本地文件 · License or local file | 源码 · Source |
| --- | --- | --- |
| uv 0.12.19 | MIT OR Apache-2.0 · `tools/LICENSE-MIT`, `tools/LICENSE-APACHE` | [astral-sh/uv 0.12.19](https://github.com/astral-sh/uv/tree/0.12.19) |
| CPython 3.12 / 3.11 | [Python license](https://docs.python.org/3/license.html) · `LICENSE.txt` | [CPython](https://github.com/python/cpython) · [python-build-standalone](https://github.com/astral-sh/python-build-standalone) |
| AstrBot 4.30.5 + WebUI | [AGPL-3.0-or-later](https://github.com/AstrBotDevs/AstrBot/blob/v4.30.5/LICENSE) · `runtime/Lib/site-packages/astrbot-4.30.5.dist-info/licenses/LICENSE` | [AstrBot v4.30.5](https://github.com/AstrBotDevs/AstrBot/tree/v4.30.5) · [ZIP](https://github.com/AstrBotDevs/AstrBot/archive/refs/tags/v4.30.5.zip) |
| pyxianyu 1.0.0 | MIT · `sdk/Lib/site-packages/pyxianyu-1.0.0.dist-info/licenses/LICENSE` | [pyxianyu v1.0.0](https://github.com/DoLovya/pyxianyu/tree/v1.0.0) |
| shipyard-neo-sdk 0.2.0 | AGPL-3.0-or-later | [Shipyard Neo v0.2.0](https://github.com/AstrBotDevs/shipyard-neo/tree/v0.2.0/shipyard-neo-sdk) |
| shipyard-python-sdk 0.2.4 | [Apache-2.0](https://github.com/AstrBotDevs/shipyard/blob/main/LICENSE) | [Shipyard Python SDK](https://github.com/AstrBotDevs/shipyard/tree/main/shipyard_python_sdk) |
