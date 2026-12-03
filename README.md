# FiredUpLynx Stream Chat

A click-through Windows overlay for streamers who want to read Twitch and TikTok chat on the same monitor as their game. The gear in the upper-right corner stays clickable while clicks elsewhere pass through to the game.

## Start on Windows

1. [Download the standalone Windows x64 app](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest/download/FiredUpLynx-Stream-Chat-Windows-x64.exe) and double-click it. Python is included. The [release page](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest) lists the checksum and third-party notices.
2. Click the **gear** in the overlay, enter your Twitch username, TikTok username, or both, and click **OK**. You can return to the gear during a stream to change channels. The overlay reconnects and remembers your choices on that Windows account.

You can adjust text size, panel width, background opacity, position, viewer counts and recent activity. The tray icon lets you hide, show or quit the overlay.

## Chat, viewers and activity

- **Twitch** reads public chat over an anonymous TLS connection to Twitch IRC. Viewer counts come from the IVR public Twitch API.
- **TikTok** uses TikTokLive to receive comments and activity from a public LIVE room and checks the selected channel's public room information for its viewer count.
- Viewer counts refresh roughly every 45 seconds. A dash means the count is unavailable. A reported zero appears as 0.
- **Streamlabs Desktop activity** is optional. It reads the Mini Feed from the Streamlabs Desktop app running on the same PC. Enable it when that app is connected to the account whose events you want to see.

The overlay keeps recent messages in memory. It saves your chosen channel names and display preferences locally. It requests Windows capture exclusion for the chat panel, gear and settings window.

## Run or build from source

Install 64-bit [Python 3.12 for Windows](https://www.python.org/downloads/windows/) and extract the source ZIP. Double-click **Start Chat.cmd** to set up its Python environment, or run these commands in PowerShell from the project folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe chat_overlay.pyw
```

To build a standalone Windows executable, run `.\build.ps1` from the extracted project folder. The build script invokes PyInstaller and writes the executable to `dist`.

## License

The application source and included artwork are distributed under the GNU General Public License, version 3 only. Python dependencies are distributed by their respective projects under their own licenses. [Application license](LICENSE) · [PyQt licensing](https://www.riverbankcomputing.com/software/pyqt/intro#license) · [TikTokLive license](https://github.com/isaackogan/TikTokLive/blob/master/LICENSE)
