# Get Twitch alerts with Streamlabs closed

Use this guide if you want FiredUpLynx Stream Chat to receive follows, subscriptions, gift subs, resub messages, Bits cheers, and incoming raids directly from Twitch. If you only want to read chat or see the viewer count, enter your Twitch username in **Gear → Channels**, click **OK**, and you're ready.

## Why register an app?

Twitch needs to know two things before it sends the overlay activity from your channel. The **Client ID** identifies the application asking for access. **Sign in to Twitch** is where you, the broadcaster, give that application permission to read your channel events. Someone who only knows the Client ID still needs your approval to access your channel this way.

“Public” describes the kind of software you're using. A desktop app runs on streamers' own computers, so it uses a sign-in method that works without an embedded client secret. Your channel's privacy settings stay under your control. [Twitch's explanation of public clients](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow)

This version of Stream Chat asks each streamer to supply their own Client ID. A release with a Client ID registered by the publisher could skip the registration steps below. Each broadcaster would still sign in and approve access to their own channel.

## 1. Get your Client ID from Twitch

1. In Stream Chat, click the **gear** beside the chat title and open **Channels**. Under **Direct Twitch alerts**, click **Register a public Twitch app**. Sign in with the Twitch account you stream from. You can also [open the registration form directly](https://dev.twitch.tv/console/apps/create).
2. Fill in the form using the table below. Complete the verification checkbox if Twitch shows it, then click **Create**.

| Field on Twitch | What to enter |
| --- | --- |
| **Name** | Choose a unique name you'll recognize when Twitch asks for approval, such as `YourChannel Stream Chat Desktop`. Replace `YourChannel` with your channel name. |
| **OAuth Redirect URLs** | Paste `http://localhost:3000` into the field, then click **Add**. Stream Chat uses a separate Twitch approval page, so you can leave that local address alone afterward. |
| **Category** | Choose **Application Integration** if offered, or **Other**. |
| **Client Type** | Choose **Public**. |

3. On Twitch's **Applications** page, find the name you just registered. Click **Manage**, then copy the **Client ID**. That's the only value you need to copy from this page. [Twitch Developer Console](https://dev.twitch.tv/console/apps)

If Twitch won't let you register, check that you've verified your account email and enabled two-factor authentication (2FA), then refresh the developer console. [Twitch's registration instructions](https://dev.twitch.tv/docs/authentication/register-app/)

## 2. Connect your channel in Stream Chat

![Stream Chat Channels tab showing the Twitch username, Client ID field and Sign in to Twitch button](images/twitch-alert-settings.png)

1. In **Gear → Channels**, check **Twitch** and enter the username of the channel you stream from.
2. Paste the **Client ID** under **Direct Twitch alerts** and click **Sign in to Twitch**. Leave the settings window open while you approve the request.
3. In the browser, confirm that Twitch shows your broadcaster account and the app name you chose. If prompted for a code, use the short code displayed in Stream Chat. Approve the request to read followers, subscriptions, and Bits. If the browser didn't open, use the [Twitch activation page](https://www.twitch.tv/activate).
4. Return to Stream Chat. When you see **Linked to @yourchannel**, click **OK** to save.

## 3. Check that alerts are ready

Reopen **Gear → Channels**. **Linked to @yourchannel** means the app saved your sign-in. **Twitch activity: Connected** means the overlay has connected to Twitch for alerts. The **Twitch · Connected** indicator on the main overlay reports the chat connection separately. If the activity status lists unavailable event types, the other connected types can still deliver alerts.

New events appear in the private **Recent activity** area when enabled. To see an event type on the overlay, open **Gear → Activity**, enable **Show activity on the overlay**, and check **Show** for that type. Streamlabs tips still come from its local Mini Feed.

If the code expires, click **Sign in to Twitch** again for a fresh one. If Twitch approves a different account, sign in to the broadcaster account you entered in **Channels** and repeat the approval.

Stream Chat saves the sign-in in Windows Credential Manager. To unlink it later, open **Gear → Channels → Disconnect Twitch**. You can also review or revoke the app in [your Twitch Connections](https://www.twitch.tv/settings/connections).
