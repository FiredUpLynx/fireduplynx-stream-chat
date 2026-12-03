# FiredUpLynx Stream Chat

A click-through Windows overlay for streamers who want to read Twitch and TikTok chat on the same monitor as their game. The gear in the upper-right corner stays clickable while clicks elsewhere pass through to the game.

## Start on Windows

1. [Download the standalone Windows x64 app](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest/download/FiredUpLynx-Stream-Chat-Windows-x64.exe) and double-click it. Python is included. The [release page](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest) lists the checksum and third-party notices.
2. Click the **gear** in the overlay, enter your Twitch username, TikTok username, or both, and click **OK**. You can return to the gear during a stream to change channels. The overlay reconnects and remembers your choices on that Windows account.

3. Open **Layout → Preview with sample chat** to try the panel before going live. Drag the sample panel around your game HUD and adjust text size, width, or opacity. Toggle **Lynx Icon** to show or hide the lynx beside “Stream chat.” **OK** saves your layout. **Cancel** restores your previous layout. Real chat continues collecting while you preview.

## Catch up during a game

Press **Ctrl+Alt+H** to open the last 100 messages from both channels. A marker shows what arrived since your last visit. Mentions of your channel stand out. Press the shortcut again while the window is active, or press **Esc**, to close it. You can change or clear the shortcut in **Layout** and open catch-up from the tray or gear. The live panel stays click-through.

Gifts, gift subs, subscriptions, Bits and tips are pinned by default. In the catch-up window, select a pin and click **Acknowledge** after thanking the viewer. In **Activity** you can choose which events appear and which stay pinned. Likes, follows and shares can each be hidden. Chat history and pending pins last for the current app session.

## Chat, viewers and activity

- **Twitch** reads public chat over an anonymous TLS connection to Twitch IRC. Viewer counts come from the IVR public Twitch API.
- **TikTok** uses TikTokLive to receive comments and activity from a public LIVE room and checks the selected channel's public room information for its viewer count.
- Viewer counts normally refresh every 45 seconds. If an update fails, the panel dims the previous count and shows its age. A dash means there is no confirmed reading yet. A confirmed zero or **Offline** replaces the previous reading.
- **Streamlabs Desktop activity** is optional. It reads the Mini Feed from the Streamlabs Desktop app running on the same PC. Enable it when that app is connected to the account whose events you want to see.

### Optional Twitch alerts with Streamlabs closed

Public Twitch chat works with just a channel name. To also receive Twitch follows, subscriptions, gift subs, resub messages, Cheers and incoming raids directly, connect your broadcaster account in **Channels → Direct Twitch alerts**.

1. Register a Twitch application for your own use. Set **Client Type** to **Public** and enter `http://localhost:3000` as the redirect URL. Copy its **Client ID**. [Twitch developer console](https://dev.twitch.tv/console/apps/create)
2. In the gear, select Twitch, enter the broadcaster's channel name and paste the Client ID. Click **Sign in to Twitch**, open the approval page, and approve the displayed code while signed in as that broadcaster.
3. Click **OK** to save the channel settings. The gear shows the activity connection status. **Disconnect Twitch** removes the saved sign-in. Streamlabs tips still require the local Mini Feed. [Twitch device authorization](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow)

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
