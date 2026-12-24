# Xianyu customer service for AstrBot

[简体中文](README.md) · **English**

Start with a simulated buyer in AstrBot's built-in WebChat and check that a staff member can take over. You can try this without a Xianyu login, a QQ account or the legacy EXE. AstrBot handles events, conversations and model calls. The plugin connects to Xianyu, checks replies against product rules and handles staff handoff.

| What you have | Where to start |
| --- | --- |
| A Windows x64 PC | Use the Windows download below and start the EXE |
| The source repository | Step 1, build the plugin ZIP |
| The plugin ZIP | Step 2, start AstrBot |
| The ZIP and a running AstrBot instance | Step 3, install the plugin and connect a staff chat |
| A working mock shop | Step 6, prepare a live shop |

The plugin declares support for AstrBot `>=4.30.5,<5`. The examples use Windows PowerShell and [uv](https://docs.astral.sh/uv/getting-started/installation/). Offline tests used AstrBot 4.30.5 on Python 3.12. Live mode also uses a separate Python 3.11 environment.

## Start here on Windows

1. Download `backend-3.0-astrbot-win-x64.zip` from [GitHub Releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases/tag/astrbot-windows-3.0-preview.1). Extract the entire archive into a new writable directory with a short path. Keep all files inside `backend` together. Use a separate directory for the legacy `backend-3.0-win-x64.zip`.
2. Double-click `backend/backend.exe` and keep the console open. **First launch requires internet access.** The bundled uv downloads Python 3.12.14, Python 3.11.16 and pinned dependencies. If interrupted, check network access, disk space and write permissions, then retry. From PowerShell in `backend`, `.\backend.exe --check` installs and verifies the dependencies. Use `.\backend.exe --init-only` to prepare the data folder and plugin without starting a server.
3. Open the [local dashboard](http://127.0.0.1:6185/), follow the terminal prompts to sign in and change your password. The launcher installs the plugin for you. **Go to step 3, item 2 to select a model.** Skip the manual Python installation and plugin upload. This EXE uses AstrBot WebUI and does not support the legacy Electron client or FastAPI endpoints.
4. Press Ctrl+C to stop. Restart with the same EXE. Keep `backend/data/` for your settings, plugins and conversations. If port 6185 is busy, stop the previous instance first. Stop the server and back up the data before upgrading. The launcher preserves an existing plugin directory. Use the plugin manager to update it.

## 1. Build the plugin ZIP from source

Open PowerShell in the repository's `3.0` directory. Check that you can see both `scripts` and `astrbot_plugin_xianyu_shop`, then run the following command.

```powershell
uv run --python 3.12 python scripts/package_astrbot.py
```

Upload `3.0/dist/astrbot_plugin_xianyu_shop.zip` in step 3. Its `.zip.sha256` checksum file is in the same directory. If Python 3.12 is already installed, `python scripts/package_astrbot.py` also works. GitHub's “Download ZIP” includes the entire repository and cannot be installed directly as a plugin.

## 2. Start AstrBot

Skip this step if AstrBot is already running. For a new installation, use a dedicated directory outside the repository. Run the initialization commands once. For an existing deployment, keep your usual startup procedure. [AstrBot installation guide](https://docs.astrbot.app/en/deploy/astrbot/package.html)

```powershell
$botDir = Join-Path $HOME 'AstrBot-Xianyu'
New-Item -ItemType Directory -Path $botDir -Force | Out-Null
Set-Location $botDir
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe astrbot==4.30.5
.\.venv\Scripts\astrbot.exe init --yes
```

Use these three lines for the first launch and subsequent mock runs. Keep this window open. This example binds the dashboard to the local machine.

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
$env:DASHBOARD_HOST = '127.0.0.1'
.\.venv\Scripts\astrbot.exe run
```

Open the [local dashboard](http://127.0.0.1:6185/). If you changed the port, use the address shown at startup. Follow the terminal and dashboard prompts for your first sign-in and set a strong password. Keep screenshots containing login details private.

## 3. Install the plugin and connect a staff chat

1. **Install the plugin.** In the WebUI plugin manager (插件管理), upload the local ZIP and enable 闲鱼店铺客服. For a manual installation, stop AstrBot, copy the complete `astrbot_plugin_xianyu_shop` folder to `data/plugins/` and restart. Choose one method. Check that `data/plugins/astrbot_plugin_xianyu_shop/metadata.yaml` exists.
2. **Select a chat model.** Add a chat model under Model Providers (模型提供商). Enter the endpoint, key and model name required by your provider. Open the configuration profile used by the shop, select that model under AI → Models (AI → 模型) and save. Try a fictional greeting in WebChat to check for a reply. You can defer this step if you only want to test the customization handoff. [WebUI guide](https://docs.astrbot.app/en/use/webui.html)
3. **Choose a staff chat.** Open a regular WebChat conversation accessible only to trusted staff. Send `/sid`. Copy both values listed below, omitting the surrounding `「」` characters. Use this same chat for every `/xy` command. [Built-in commands](https://docs.astrbot.app/en/use/command.html)
4. **Authorize the operator.** In the profile used by the staff chat, go to Access Control → Administrators → Administrator IDs (访问控制 → 管理员 → 管理员 ID). Add your `UID` and save. Only grant this role to trusted staff because it also gives them administrative access to AstrBot. [Administrator settings in Chinese](https://docs.astrbot.app/dev/astrbot-config.html)
5. **Add a mock shop.** Open Bots (机器人) and add 闲鱼店铺 (`xianyu_shop`). Use `shop_demo` as the instance ID, select `mock` and paste the full UMO into `operator_umo`. Keep the other defaults. Save and enable the instance. If the platform is missing, check that the plugin is enabled and restart AstrBot.

| Value from `/sid` | Destination | How to recognize it |
| --- | --- | --- |
| `UID` | Administrator IDs | Identifies the person sending the commands |
| `UMO` | `operator_umo` on the shop instance | Identifies the chat receiving alerts. Copy the full value, such as `webchat:FriendMessage:…`, including the prefix and separators. The Session ID alone is insufficient |

A new WebChat conversation has a different UMO. For another messaging platform, use a private chat or staff-only group that supports proactive messages. Run `/sid` there again. Group session isolation may give different staff members different UMOs. Verify each operator and keep alerts away from buyer-facing channels.

## 4. Walk through a simulated conversation

> `mock` exchanges no messages with Xianyu. Ordinary questions can still call the configured model and incur charges. Use fictional data.

**Test the handoff first.** Send this command in the staff chat. Keep the Chinese question (“Can you customize it?”) so it matches the customization rule.

```text
/xy test shop_demo 可以定制吗
```

Look for 模拟消息已入队 (queued), then a separate alert headed `闲鱼 shop_demo · <ticket> · customization`. The simulated buyer receives “收到您的定制需求，具体要求和能否制作还需要核实。” This acknowledges the request pending review. Automatic replies pause without calling the model.

```text
/xy list
```

Expect `shop_demo <ticket> 人工 customization`. Copy the 16-character conversation ID and replace `<ticket>` below, including the angle brackets. **Send one line at a time and wait for each response.**

```text
/xy info <ticket>
/xy reply <ticket> 我先核对一下规格。
/xy resume <ticket>
```

Check for 人工 (staff handling), then 人工回复已提交，自动回复保持暂停。 (staff reply submitted, automation still paused), then 已恢复。 (resumed). Resuming affects future messages only. Each mock instance reuses the same buyer and conversation. If a previous run left it paused, resume it before repeating the exercise.

**Test an automatic reply.** With a chat model configured, send the greeting below.

```text
/xy test shop_demo 你好
```

Once a model reply passes the checks, the staff chat should receive an 自动回复 (automatic reply) alert with a short preview. If the conversation goes back to staff, use `/xy info <ticket>` to see why and check step 7. Try `/xy pause <ticket>` and `/xy resume <ticket>` to verify manual control.

## 5. Staff commands and platform settings

Commands require both AstrBot administrator privileges and an exact match with the configured `operator_umo`. Slash commands from buyers cannot trigger staff actions. Replace each placeholder, including the angle brackets. Use the conversation ID for `<ticket>` and the platform instance ID for `<id>`.

| Command | Effect |
| --- | --- |
| `/xy list` | Show up to 15 recent active conversations per authorized instance, with IDs and status |
| `/xy info <ticket>` | Show automation status, the reason for handoff and the last notification status |
| `/xy pause <ticket>` | Pause automation for the whole Xianyu conversation and discard any reply still being generated |
| `/xy reply <ticket> <text>` | Send 1–200 characters to the current buyer and keep automation paused. In live mode this sends a real message |
| `/xy resume <ticket>` | Resume automatic replies for new messages only |
| `/xy item <ticket> <text>` | Replace the current item's supplementary notes with 1–2,000 characters, shared for that item in this shop. Mock questions carry no item ID |
| `/xy test <id> <question>` | Submit a question of 1–500 characters to a specific `mock` instance |

| Field | What to enter |
| --- | --- |
| `id` | Use a unique, stable ID without colons for each instance, such as `shop_demo` or `shop_live` |
| `mode` | Defaults to `mock`. Select `live` to connect a real shop |
| `operator_umo` | Empty by default. Required for staff commands and live mode |
| `provider_id` | Leave blank to use the chat model AstrBot selects for the buyer conversation. To pin a provider, enter its configured ID. Keep credentials out of this field |
| `timeout_seconds` | Combined time limit for item lookup and model generation. Defaults to 45 seconds, range 5–120 |
| `notify_every_message` | Off by default. Enable to send a redacted summary of every inquiry. Mock instances with a staff chat always report results |
| `cookie_env` | Environment variable name only. Defaults to `XIANYU_COOKIE`. For multiple shops, use separate names such as `XIANYU_A_COOKIE` and `XIANYU_B_COOKIE`. Never enter the cookie here |

## 6. Connect a live shop

**Stop any other auto-responder for this shop first.** Make sure someone is monitoring the staff chat and can verify delivery in Xianyu. A `live` instance exchanges real messages. Only connect a shop you are authorized to manage.

### Windows EXE users

The launcher already sets up the separate SDK. Stop the running EXE and open PowerShell in `backend`. Use the masked prompt below to supply the full cookie for your authorized shop. Read the credential requirements and precautions under “Make the login available to AstrBot” below. Then go directly to “Verify delivery and plan for rollback” and skip the manual installation steps.

```powershell
$secret = Read-Host 'XIANYU_COOKIE' -AsSecureString
try {
    $env:XIANYU_COOKIE = [System.Net.NetworkCredential]::new('', $secret).Password
    .\backend.exe
} finally {
    Remove-Item Env:XIANYU_COOKIE -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

### Install and check the isolated Xianyu SDK

If you followed step 2, open a new PowerShell window and run the commands below. For an existing deployment, change the first line to enter your AstrBot working directory. Create the SDK environment and install dependencies once.

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
uv venv --python 3.11 .venv-xianyu
uv pip install --python .venv-xianyu/Scripts/python.exe pyxianyu==1.0.0
$env:XIANYU_PYTHON = (Resolve-Path .venv-xianyu/Scripts/python.exe).Path
& $env:XIANYU_PYTHON -I -B data/plugins/astrbot_plugin_xianyu_shop/_xianyu_worker.py --check
```

The expected output is `pyxianyu 1.0.0`. This checks the SDK only. Login, connectivity and delivery still need to be verified. On Linux, use `.venv-xianyu/bin/python`. For containers, both the interpreter and plugin must run inside the AstrBot container.

### Make the login available to AstrBot

Stop the AstrBot process used for the mock run. For ongoing deployments, use your deployment's secret manager to supply `XIANYU_PYTHON` (the absolute path to the separate interpreter) and `XIANYU_COOKIE` (the complete, valid shop cookie with a numeric `unb` and an `_m_h5_tk` value, without the `Cookie:` prefix). Restart AstrBot after changing its environment.

For a temporary local run, use the following commands in a fresh PowerShell window. Enter the cookie only at the masked prompt. Repeat for each new launch. Keep the actual value out of commands, chats, screenshots, logs, plugin settings and the repository.

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
$env:DASHBOARD_HOST = '127.0.0.1'
$env:XIANYU_PYTHON = (Resolve-Path .venv-xianyu/Scripts/python.exe).Path
$secret = Read-Host 'XIANYU_COOKIE' -AsSecureString
try {
    $env:XIANYU_COOKIE = [System.Net.NetworkCredential]::new('', $secret).Password
    .\.venv\Scripts\astrbot.exe run
} finally {
    Remove-Item Env:XIANYU_COOKIE -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

The masked prompt keeps the value out of command history. AstrBot and its plugins can still read the process environment, so load only trusted plugins. The plugin passes the cookie to its local SDK subprocess through standard input.

### Verify delivery and plan for rollback

1. In Bots, create a separate `shop_live` instance. Select `live`, enter the verified `operator_umo` and set `cookie_env` to the correct variable name. Enable `notify_every_message` for the first checks. Save and enable the instance.
2. Use a buyer account you control to send an ordinary question and a customization request. Confirm that replies reach only the original conversation, alerts reach the intended staff and automation stops after handoff. Test a staff reply and resume using the live ticket. `/xy test` works only with mock instances.
3. Test reconnection and send failures in a controlled environment. If anything goes wrong, disable the affected instance immediately and compare the records on both sides. To roll back, disable the plugin's shop instance before starting the legacy client and recheck which conversations need staff. For upgrades, disable the shop, update and reload the plugin, then re-enable the shop. Preserve AstrBot's data.

## 7. Troubleshooting

| Symptom | What to check |
| --- | --- |
| No response to `/sid` or `/xy list` | Check built-in commands and the `/` prefix. Return to the original staff chat and confirm the UID, full UMO, administrator profile, plugin and enabled instance. 暂无活动会话 means the command worked and there are no active conversations yet |
| Only a queue acknowledgement, or 待处理 (pending) | Reopen the original WebChat conversation and check its history. Verify proactive messaging support and the UMO. 已提交 (submitted) means the request was accepted. Verify actual delivery separately |
| `model_unavailable` or `price_promise` | For the first, check the chat model, provider ID, item lookup and timeout. The second flags a price or promise that failed validation. Verify the facts, reply manually and resume when appropriate |
| 当前会话没有商品编号 (no item ID), or a missing ticket | `/xy item` requires an inquiry with an item ID. After a restart, wait for another buyer message, then use `/xy list` for the active ticket |
| The instance is running but no live messages arrive | Check both environment variables at startup, cookie validity, the SDK check and platform restrictions. A running process alone cannot confirm a successful login |
| `send_unconfirmed` or 写出结果未知 (send outcome unknown) | Keep automation paused. Check Xianyu before deciding whether to resend manually. The plugin does not retry an uncertain send automatically |

## Data, privacy and migration scope

- AstrBot's `ConversationManager` separates history by platform instance, shop, buyer, conversation and item. A follow-up without an item ID reuses the latest item in that conversation while the process runs. Staff replies enter the history. The plugin takes valid dialogue from the last 20 records, calls `Context.llm_generate` and checks prices, promises, sensitive information and pause status before sending. It does not forward tool calls or streaming fragments.
- AstrBot's plugin key-value store keeps pause state, the last 1,024 deduplication IDs per conversation and item notes. Each instance holds up to 4,096 reply destinations in memory. Identical messages with neither an ID nor a timestamp may be combined within 60 seconds. Review records manually after a power failure or interruption.
- The model and staff chat may receive redacted text. Rules can miss personal information. Limit which plugins can access buyer messages and manage logs, secrets and retention periods carefully.
- The plugin supports text messages and routes incoming images to staff. Image recognition and outbound images are unavailable. The legacy QR login UI, FastAPI endpoints, historical data, scheduled learning, dashboard scraping and personal WeChat driver have not been migrated. The repository's MIT license applies to this directory. [Platform adapter guide in Chinese](https://docs.astrbot.app/dev/plugin-platform-adapter.html) · [AstrBot v4.30.5 source](https://github.com/AstrBotDevs/AstrBot/tree/v4.30.5)

## Offline verification for developers

Run these commands in the source tree's `3.0` directory using separate development environments. The integration test uses temporary SQLite storage and the real AstrBot plugin manager, platform manager and message pipeline. It simulates the model and Xianyu network. Without the SDK, the host environment skips two tests that the second suite covers.

```powershell
uv venv --python 3.12 .venv-astrbot
uv pip install --python .venv-astrbot/Scripts/python.exe astrbot==4.30.5 pytest pytest-asyncio ruff
.\.venv-astrbot\Scripts\python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests
.\.venv-astrbot\Scripts\ruff.exe check --config service/pyproject.toml astrbot_plugin_xianyu_shop astrbot_tests scripts/package_astrbot.py
uv venv --python 3.11 .venv-xianyu
uv pip install --python .venv-xianyu/Scripts/python.exe pyxianyu==1.0.0 pytest pytest-asyncio
.\.venv-xianyu\Scripts\python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests/test_transport.py
```
