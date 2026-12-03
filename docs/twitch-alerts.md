# Get Twitch alerts with Streamlabs closed

Sign in once to receive follows, subscriptions, gift subs, resub messages, Bits cheers, and incoming raids from your own Twitch channel. If you only want to read chat or see the viewer count, enter your channel name in **Gear → Channels** and click **OK**.

## Connect your channel

1. Click the **gear** beside the chat title. In **Channels**, check **Twitch** and enter the username of the channel you stream from.
2. Under **Direct Twitch alerts**, click **Sign in to Twitch**. Leave the settings window open while your browser opens Twitch.
3. In your browser, check that you're signed in as the broadcaster you entered. If Twitch asks for a code, enter the short code shown in Stream Chat. Approve the request to read followers, subscriptions, and Bits. If the browser didn't open, visit the [Twitch activation page](https://www.twitch.tv/activate).
4. When Stream Chat shows **Linked to @yourchannel**, click **OK** to save.

![Channels tab with an example Twitch username and the Sign in to Twitch button under Direct Twitch alerts](images/twitch-alert-settings.png)

The app registration belongs to FiredUpLynx Stream Chat. Each broadcaster approves access to their own channel through Twitch, and Stream Chat saves that broadcaster's sign-in in Windows Credential Manager.

## Check that alerts are ready

Reopen **Gear → Channels** and look for **Twitch activity: Connected**. This means the overlay is ready to receive new alerts. **Linked to @yourchannel** means your sign-in is saved. The connection indicator next to chat on the main overlay tracks chat messages separately.

New events appear in the private **Recent activity** area. Choose which ones you see in **Gear → Activity**. Enable **Show activity on the overlay**, then check **Show** for each event type you want. Streamlabs tips still come from the local Streamlabs Mini Feed.

## If sign-in gets stuck

- **The code expired.** Click **Sign in to Twitch** again to get a fresh code.
- **Twitch is showing a different account.** Switch to your broadcaster account on Twitch before approving. The username must match the one you entered in Stream Chat.
- **Settings asks for a Client ID.** You're using the older sign-in screen. The shared sign-in button is included in version 1.2.0 and later. If you already linked an account on 1.1.x, your saved connection carries over when you upgrade. [Download the current version](https://github.com/FiredUpLynx/fireduplynx-stream-chat/releases/latest)

## Disconnect your channel

Open **Gear → Channels → Disconnect Twitch**. You can also see which apps you've authorized and revoke their access in [your Twitch Connections](https://www.twitch.tv/settings/connections).
