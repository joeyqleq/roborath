# RoboRath control room

Open **RoboRath** from your desktop or applications launcher. The shortcut starts the persistent private SSH tunnel to ORA3 and opens a signed-in browser session. The dashboard address is [127.0.0.1:8730](http://127.0.0.1:8730/). Sign-in tickets expire after 45 seconds and are single-use. Browser sessions expire after 12 hours. If a browser session expires or the dashboard restarts, reopen the launcher.

## Sections

| Page | Controls |
|---|---|
| Overview | Current Twitch room and voice, stream state, captured chat activity, connection health, power, pause, move |
| Rooms | Saved Twitch channels, allowed Discord channels and DMs, personal WhatsApp conversation, voice and activity level, cooldown, hourly ceiling, active speakers and history window |
| Profiles | Save voice notes, create or delete custom profiles, choose model route, reset built-in voices |
| Triggers | Create and edit room-specific phrase rules, choose fixed reply or generated response, preview against limits |
| Access | Owner-only or public Twitch access, individual and grouped invoke grants, revocation, quotas and pacing |
| Connections | Twitch joins and native replies, Discord and WhatsApp setup, provider credentials, provider switches |
| Modules | Turn built-in functions on or off |
| Stream tools | Owner-only one-shot replies, welcomes, reminders, Mario Kart and contextual notes |
| Archive | Retained Twitch transcript, room and stream selection, literal search, counts and coverage gaps |
| Markets | Delayed index and currency quotes, comparison around an event, private TASE exports |
| Usage & logs | Daily estimated inference spend, caps, request outcomes, latency, worker status and operator changes |

Use Rooms to choose how readily RoboRath joins a discussion. Its planner tracks recent activity and recurring topics in that room, applies the selected profile, skips unsafe input and checks the minimum speakers, cooldown and hourly ceiling. Quiet, balanced and lively modes have different activity requirements. The Off setting allows saved phrase rules only. Set the hourly maximum to zero to disable all unsolicited replies in a room.

The default model for every conversational voice is `uncensored/qwen4-35b-a3b` through LuceRouter. Alexis, Rusty and Steve are pinned to that model. Other voices can be reassigned by the dashboard owner. A pinned Qwen request cannot silently fall back to a different model. AI budget limits are shared across workers.

## Connect other platforms

- [Discord](discord.md) explains official bot and user-installed slash commands, approved channels, and permissions.
- [WhatsApp](whatsapp.md) describes creator-only personal agent access and the API setup.
- [Market research](market.md) describes sources, session comparisons and the TASE licensing constraints.

The platform identity is required before a connection can operate. Save its credential in Connections, enable the platform and approve its room in Rooms. A Discord server must permit the application to join and read messages before it can interject into ordinary conversation. Alexis's adult voice requires an age-restricted Discord app and channel, an enabled adult room and explicit speaker opt-in. Other rooms use non-graphic humor.

## Extending the bot

Create a custom profile or trigger directly in the dashboard. Module toggles cover supported integrations. A new executable connector requires an implementation and a registered control in `operator_settings.py`. Secrets are stored as protected files on the server and are never returned in dashboard HTML.

The original arcade console visual style uses a pixel robot, compact navigation and legible control panels. Design patterns and architectural inputs are documented in [bot comparison](bot-comparison.md) and [channel architecture](channel-architecture.md).
