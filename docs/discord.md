# Discord transport

Use an official Discord application and bot account. Create an application in the
[Developer Portal](https://discord.com/developers/applications), add a bot, and
save its application ID and bot token under Connections → Discord in the RoboRath dashboard. Never use a
personal account token or commit a bot token.

## Server installation

On the Installation page enable Guild Install with `bot` and
`applications.commands` scopes if using slash commands. Request View Channels,
Send Messages, Read Message History, and Send Messages in Threads if needed.
An authorized server member must install the bot. Administrator permission is
unnecessary. Channel overrides and private thread membership still apply.

Enable Message Content Intent on the Bot page for ordinary chat and prefix
commands. Discord may require approval for larger apps. Server Members and
Presence intents are unnecessary. With message content disabled, Discord may
provide content for direct messages and mentions, subject to its exceptions.

Enable Developer Mode in Discord to copy channel or thread IDs. In Connections, use Find rooms or enter its ID manually in Rooms. Configure each allowed channel or thread separately. An allowed parent does not automatically
allow its threads. Direct messages require a separate `dm:USER_ID` entry.
Group DMs are excluded. Empty allowlists receive nothing.

The transport passes scoped messages to RoboRath with direct, addressed,
reply-to-bot and adult-room flags. The application decides whether to answer.
Replies use Discord's native reply mechanism with mentions disabled. Long
answers are split into messages. A failure after a chunk can leave a partial
response visible.

## Optional user installation

Enable User Install and the `applications.commands` scope in the Developer
Portal. The user can install the app to their account and invoke its commands
where Discord permits external apps. This does not give the bot access to
ordinary server messages. Server policies may restrict public responses or
commands. Configure the applicable channel ID in RoboRath's allowlist.

Enable the slash handler in Connections and click Register /rr to create or update the global `/rr text` command. This uses Discord's single-command endpoint and leaves
other commands intact. It can update an existing global command named rr.
Registration can take time to appear. The application's install contexts must
be enabled in the portal. No registration occurs on startup.

## Transport API

`await run(token, receive, status, rooms, *, message_content=True, slash=False)`
runs until cancelled. `rooms()` returns the current set of string IDs.
`status(text)` is synchronous. The transport awaits
`receive(room_id, sender_id, message_id, text, send, *, direct, addressed,
reply_to_bot, adult_room, room_name)`. `await send(answer)` returns None on
success and raises on failure. Slash requests are passed as `!rr TEXT`.

`await discover(token)` lists guild text channels and active threads as
ID/name pairs. It requires the bot to be installed in those guilds. The
operator can enter IDs manually for user-installed commands. Discovery does
not include archived threads or DMs.

Discord's [installation guide](https://docs.discord.com/developers/quick-start/getting-started)
and [application command reference](https://docs.discord.com/developers/interactions/application-commands)
describe platform permissions and command contexts.
