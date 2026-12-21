# RoboRath commands

**Start every command with `!rr`.** For a normal question, just type `!rr` followed by the question. RoboRath routes it based on what you ask.

## Everyday chat

| Type this | What it does |
|---|---|
| `!rr help` | Shows the in-chat guide. Try `!rr help stats` or `!rr help trackid` for a specific topic. |
| `!rr tell me a joke about billionaires` | Chats, jokes, or answers a question. |
| `!rr latest Israel news` | Looks up recent reports and links a source when available. |
| `!rr how many words have I said?` | Counts your captured chat this stream. You can also ask for messages, characters, or when someone first spoke. |
| `!rr leaderboard by characters` | Ranks current-stream chatters. Try `!rr leaderboard by words` or `!rr leaderboard by messages`. |
| `!rr has my username been searched for in Israel in the last 60 days?` | Checks Google Trends for detectable interest. You can supply a different name or country. |
| `!rr remind 20m stretch` | Sets a reminder. Use `!rr reminders` to list them and `!rr reminder cancel 4` to cancel reminder 4. |

Chat stats cover messages RoboRath received. Character counts exclude spaces and username mentions. First speech means the first captured message. Trends can miss low-volume searches.

## Music and games

| Type this | What it does |
|---|---|
| `!rr trackid` or `!rr track id` | Identifies a track from the current live stream. Viewers get two attempts per rolling 24 hours, separate from chat invokes. Joeyleq has no per-user cap. |
| `!rr market`, `!rr market 5` or `!rr market 20` | Shows delayed Israeli index, global benchmark and USD/ILS moves over the chosen trading-session window. |
| `!rr artist Roni Size` | Looks up an artist and available catalog stats. If you get a shortlist, use `!rr artist 1` to choose the first result. |
| `!rr mario scores` | Shows confirmed wins for this session. Use `!rr mario leaderboard` for all-time wins. |
| `!rr win joey` | Reports a first-place finish during Mario mode. Two matching votes confirm it. |

## Privacy

- `!rr privacy` explains what RoboRath captures from public chat for up to 30 days.
- `!rr optout` deletes your stored chat data and stops future capture for your account.
- `!rr optin` resumes capture for new messages.

## Owner controls

Only Joeyleq can use these. Use the person’s Twitch username, with no tag required.

| Type this | What it does |
|---|---|
| `!rr status` | Shows the bot’s current state. |
| `!rr show access` | Lists access and allowances. Use `!rr show access 2` for page two. |
| `!rr give saeedmsr 5 invokes` | Gives Saeed five more invokes for this stream. |
| `!rr give saeedmsr and turbojonny5 3 invokes` | Gives each user three more invokes. |
| `!rr give saeedmsr unlimited invokes` | Lifts Saeed’s invoke cap for this stream. |
| `!rr set saeedmsr to 3 invokes` | Sets the total cap, including uses already spent. |
| `!rr remove 1 invoke from saeedmsr` | Reduces Saeed’s current allowance by one. |
| `!rr remove saeedmsr` | Revokes Saeed’s access. |
| `!rr global allow` | Reopens viewer access and adds five invokes per viewer for this stream. Individual blocks still apply. |
| `!rr global turn off` | Blocks all viewer invokes. Joeyleq retains access. |
| `!rr stop talking` / `!rr resume talking` | Pauses or resumes chat replies. |
| `!rr die` / `!rr rise` | Powers the bot off or back on. The off state persists across streams and restarts. Only Joeyleq can wake it. |
| `!rr summarize our entire chat so far` | Summarizes captured chat. Archive access is owner-only. |
| `!rr move to rath_bone` | Moves RoboRath to that channel. Send it in the room the bot currently occupies. |
| `!rr profile status` | Shows the voice for this channel. Switch with `!rr profile rollers` (D&B), `!rr profile afterhours` (techno/house), `!rr profile rath`, `!rr profile neutral`, or `!rr profile auto`. |

The normal viewer allowance is five invokes per stream when public access is enabled and no override applies. Extra invokes reset with the stream. Explicit access blocks, cooldowns, and provider limits can still apply.

Use `!rr profile alexis`, `!rr profile rusty`, or `!rr profile steve` for the additional voices. The [owner dashboard](dashboard.md) can save custom voices, triggers, room-level activity, access and limits for each platform. Every voice defaults to Qwen4 35B via LuceRouter.
