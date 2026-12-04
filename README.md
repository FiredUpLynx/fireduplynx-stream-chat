# FiredUpLynx Stream Chat

A click-through Windows overlay for streamers who want to read Twitch and TikTok chat on the same monitor as their game. The gear in the upper-right corner stays clickable while clicks elsewhere pass through to the game.

## Start on Windows

1. [Download the standalone Windows x64 app](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest/download/FiredUpLynx-Stream-Chat-Windows-x64.exe) and double-click it. Python is included. The [release page](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest) lists the checksum and third-party notices.
2. Click the **gear** in the overlay, enter your Twitch username, TikTok username, or both, and click **OK**. You can return to the gear during a stream to change channels. The overlay reconnects and remembers your choices on that Windows account.
3. Open **Layout → Preview with sample chat** to try the panel before going live. Drag the sample panel around your game HUD and adjust text size, width, or opacity. Toggle **Lynx Icon** to show or hide the lynx beside “Stream chat.” **OK** saves your layout. **Cancel** restores your previous layout. Real chat continues collecting while you preview.

## Shortcuts for game night

| Default shortcut | Action |
| --- | --- |
| **Ctrl+Alt+L** | Switch between the full **Lobby** panel and the compact **Ingame** header. |
| **Ctrl+Alt+M** | Save the current recording time as a clip marker. |
| **Ctrl+Alt+H** | Open or close catch-up. |

Change or clear any shortcut in **Gear → Layout**. Stream Chat opens in Lobby. In **Gear → Ingame**, choose which mentions or pinned events can expand the header for eight seconds. Other messages still collect in catch-up. The layout switch controls only the chat overlay and works independently of your streaming scenes.

### Catch up during a game

Press **Ctrl+Alt+H** to open the last 100 messages from both channels. A marker shows what arrived since your last visit. Mentions of your channel stand out. Press the shortcut again while the window is active, or press **Esc**, to close it. Catch-up also opens from the tray or gear.

Gifts, gift subs, subscriptions, Bits and tips are pinned by default. In the catch-up window, select a pin and click **Acknowledge** after thanking the viewer. In **Activity** you can choose which events appear and which stay pinned. Likes, follows and shares can each be hidden. Chat history and pending pins last for the current app session.

## Mark highlights and save a stream recap

1. Open **Gear → Layout → Clip markers and session recap** and click **Start session** when you want to begin saving activity. You can also open this window from the tray.
2. When you start a recording in Streamlabs, TikTok LIVE Studio or another recorder, click **Start / sync recording clock**. If the recording is already running, enter its elapsed time. Press **Ctrl+Alt+M** during play to capture a timestamp without leaving the game. For a new recording file, start a new session so its timecodes have their own list.
3. Click **End session** to open **Stream recap**. Expand a platform and activity category to see the viewers and quantities reported by the connected feeds. Use the **Clip markers** tab to rename highlights. Each tab has its own CSV export.

The recap counts activity received while the session is active. It can miss events while Stream Chat is closed or a feed is disconnected. When Streamlabs reports a community gift and its individual recipients without a shared ID, the recap matches the giver, quantity and a five-second window. Separate gifts from the same giver in that window can be grouped together. Check your platform dashboard for payouts.

Starting a session saves markers and recap data on this PC at `%LOCALAPPDATA%\FiredUpLynx Stream Chat\sessions.sqlite3`. Reopening with the same channels resumes an active session. Changing channels ends it. Use the session picker to revisit, export or delete a saved session.

## Update the Windows app

Open **Gear → Updates → Check for updates** to see your installed version, the latest GitHub release and its notes. If a newer version is available, choose **Download and install when I quit**. Stream Chat verifies the Windows download against GitHub’s SHA-256 digest. You can cancel the scheduled installation before quitting. After your stream, quit from the tray and use your usual shortcut the next time you open the app.

## Chat, viewers and activity

**v1.4.0 preview (unreleased).** In this sample chat, Nova’s Twitch VIP and subscriber badges appear beside their name. Ember’s TikTok moderator badge appears beside theirs.

![Stream Chat preview showing VIP and Sub beside Nova on Twitch and Mod beside Ember on TikTok](docs/images/chatter-titles.png)

- **Twitch** reads public chat over an anonymous TLS connection to Twitch IRC. Viewer counts come from the IVR public Twitch API.
- **TikTok** uses TikTokLive to receive comments and activity from a public LIVE room and checks the selected channel's public room information for its viewer count.
- Viewer counts normally refresh every 45 seconds. If an update fails, the panel dims the previous count and shows its age. A dash means there is no confirmed reading yet. A confirmed zero or **Offline** replaces the previous reading.
- **Streamlabs Desktop activity** is optional. It reads the Mini Feed from the Streamlabs Desktop app running on the same PC. Enable it when that app is connected to the account whose events you want to see.

### Optional Twitch alerts with Streamlabs closed

Public Twitch chat works with just a channel name. To receive follows, subscriptions, gift subs, resub messages, Bits cheers, and incoming raids with Streamlabs closed, open **Gear → Channels**, enter your Twitch username, and click **Sign in to Twitch**. Approve access in your browser, then click **OK** in Stream Chat. [Twitch alerts setup guide](docs/twitch-alerts.md)

The app saves channel names and display preferences on your PC. Twitch tokens use Windows Credential Manager. The panel, settings, sample preview and catch-up window request Windows capture exclusion. Check your recording preview with the capture method you plan to use.

## Run or build from source

Install 64-bit [Python 3.12 for Windows](https://www.python.org/downloads/windows/) and extract the source ZIP. Double-click **Start Chat.cmd** to set up its Python environment, or run these commands in PowerShell from the project folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe chat_overlay.pyw
```

To run the offline checks from the project folder, use `.\.venv\Scripts\python.exe -m unittest discover -s tests`. To build the standalone Windows executable, run `.\build.ps1`. The build script invokes PyInstaller and writes the executable to `dist`.

## License

The application source and included artwork are distributed under the GNU General Public License, version 3 only. Python dependencies are distributed by their respective projects under their own licenses. [Application license](LICENSE) · [PyQt licensing](https://www.riverbankcomputing.com/software/pyqt/intro#license) · [TikTokLive license](https://github.com/isaackogan/TikTokLive/blob/master/LICENSE)
