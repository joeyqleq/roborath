# RoboRath command reference

This matrix describes the local source after the 2026-11-10 command audit. It does not prove that any particular revision is installed on ORA3. The deployed revision, owner-only QA flag, relay health and stream state must be checked on the host before interpreting a missing reply. During owner-only QA, verified owner ID `1414798445` is the only account allowed to receive chat replies, regardless of grants.

## Chat and verification

| Command | Who can use it | Effect and limits | Source status |
|---|---|---|---|
| `!ask tell me a joke about billionaires` | Owner; explicitly granted conversation users when public testing is enabled; streamer when enabled | One short conversation reply; ordinary viewer cooldown is 8 seconds; global reply pacing is 4 seconds | Implemented; actual provider availability varies |
| `!rr ask is the Moon tidally locked?` | Same as `!ask` | Explicit conversation alias | Implemented |
| `RoboRath, is the Moon tidally locked?` | Same as conversation | Explicit natural-language invocation | Implemented |
| `@roborath ask is the Moon tidally locked?` | Same as conversation | Explicit mention invocation | Implemented |
| `!rr fact the Earth is flat`, `!rr check the Earth is flat`, `@roborath fact the Earth is flat`, `RoboRath, fact the Earth is flat` | Same eligibility as `!verify` | Explicit quick-check aliases | Implemented |
| `!rr verify deep how do seasons happen?`, `@roborath verify deep how do seasons happen?`, `RoboRath, verify deep how do seasons happen?` | Same eligibility as deep verification | Explicit deep-check aliases | Implemented |
| `!rr research history of Maoism`, `@roborath research history of Maoism`, `RoboRath, research history of Maoism` | Same eligibility as research | Explicit research aliases | Implemented |
| `!search latest NASA moon news` | Owner; explicitly granted conversation users when public testing is enabled; streamer when enabled | Current web discovery; snippets are not verified articles; 8-second viewer cooldown | Implemented with DDGS/Bing fallback; cluster search integration remains under evaluation |
| `!verify the Earth orbits the Sun` | Owner; granted fact users when enabled; streamer when enabled | Quick claim verdict and verified citation; 1 fact use per viewer per stream by default; one Twitch message | Implemented in parser; relay must be enabled and healthy |
| `!verify deep why do seasons happen?` | Owner; granted research users when enabled; streamer when enabled | Explicit deeper, sourced answer; 1 research use per viewer per UTC day by default; at most 2 Twitch messages | Implemented in parser; relay must be enabled and healthy |
| `!check the Earth is flat` / `!fact the Earth is flat` | Same as quick verification | Backward-compatible quick fact-check aliases | Implemented |
| `!research history of Maoism` | Same as deep verification | Backward-compatible research command | Implemented |
| `!verify` / `!fact` / `!research` without a question | Authorized sender only | Returns a concrete usage example and consumes no quota | Implemented for legacy verbs; unified usage is documented in Twitch help |

The quick/deep choice is explicit; `!verify` defaults to the quick fact allowance. Prefix its question with `deep` or `research` to select the research allowance. This deterministic selection is not an uncertainty classifier. Use deep mode for open-ended explanation, contested historical context, or multiple related claims. Both modes require source-backed evidence; a failed relay must refund the allowance.

## Help

| Command | Effect |
|---|---|
| `!rr help` or `!rr help 1` | Ask, search and verify examples |
| `!rr help 2` | Mario controls and score reports |
| `!rr help 3` | Watches, reminders, privacy and opt-out |
| `!rr help 4` | Owner access and silence controls |
| `!rr help ask`, `search`, `verify`, `fact`, `research`, `mario`, `alerts`, `triggers`, `reminders`, `privacy`, `permissions`, `admin` | Focused help for one topic |
| `!rr commands` or `!rr commands 1` | Same as help page 1 |
| `!rr commands 2`, `3`, `4` | Same as the corresponding help page |

Each help response is ordinary chat text and is kept below 420 UTF-8 bytes. Examples are concrete; angle-bracket placeholders are not sent to chat.

## Mario Kart

| Exact syntax | Who may use it | Effect |
|---|---|---|
| `!rr mario status` or `!rr mario` | Any admitted chatter | Shows mode, round and roster count |
| `!rr mario scores` | Any admitted chatter | Current-session confirmed wins |
| `!rr mario leaderboard` | Any admitted chatter | All-time confirmed wins |
| `!rr win joey` or `?! joey` | Any admitted chatter while mode is on | Reports a first-place winner; two distinct matching reports confirm it |
| `!rr mario on`, `off`, `reset`, `roster raf moodbasket joey`, `next` | Verified owner only | Starts/stops/resets a session, sets 2–12 player names, or advances after winner confirmation; mode expires after five hours |

No second/third-place data is inferred. Mario state never substitutes for ordinary question answers.

## Watches, reminders and privacy

| Exact syntax | Who may use it | Effect and limits |
|---|---|---|
| `!rr remind 20m stretch your legs` | Any admitted chatter | Schedules a text reminder in 1 minute to 7 days; at most five outstanding per user and 50 total |
| `!rr watch phone => knock knock` | Verified owner only | Adds a literal public-chat phrase watch; at most three active watches per owner, 12-hour expiry and five-minute cooldown |
| `Whenever you hear the word phone, say knock knock` | Verified owner only | Creates or updates a named whole-word rule; deterministic case-insensitive, punctuation-tolerant matching; one response at most per incoming message |
| `!rr rule add phone-joke when phone => knock knock` | Verified owner only | Same named-rule configuration in explicit form; `edit` replaces the named rule |
| `!rr rule list` | Verified owner only | Lists configured rule names and enabled state |
| `!rr rule test phone-joke The phone rang` | Verified owner only | Tests a sample locally without posting its response |
| `!rr rule enable phone-joke`, `disable phone-joke`, `remove phone-joke` | Verified owner only | Enables, pauses, or deletes a named rule |
| `When someone speaks for the first time in a stream, say Welcome to the chaos.` | Verified owner only | Sets a first-message welcome; deduplicated by immutable user ID and stream ID |
| `!rr welcome set Welcome to the chaos.` / `!rr welcome off` | Verified owner only | Set or pause the first-message welcome |
| `!privacy` | Any admitted chatter | Reports received public chat and derived excerpts up to 30 days, activity counts up to 30 days, and deletion/opt-out controls |
| `!forgetme`, `!optout`, or `!stop` | Any chatter | Deletes the user's stored bot data and opts out of future interaction/logging |
| `!optin` | Any chatter | Clears the user's opt-out |
| `!rr id` | Any admitted chatter | Shows the sender's immutable Twitch user ID |
| `!ask what did chat say about Mao three hours ago?` | Owner; explicitly granted conversation users when public testing is enabled; streamer when enabled | Stream-scoped transcript retrieval with available time/user attribution; results cannot cover messages missed while disconnected | Implemented locally; live deployment not verified |

Named rules use deterministic whole-word, case-insensitive text matching with punctuation tolerance; they are not semantic context rules and do not call an LLM. Maximum 20 owner rules; cooldown is 1 minute to 24 hours (default five minutes); at most one response per incoming message. First-chat welcomes are deduplicated per user and stream. The older `!rr watch` command is source-supported and currently owner-only, with a 12-hour expiry and five-minute cooldown. Its matcher is case-folded substring matching, so `phone` can match inside `headphone`. Reminders and automation controls are persisted; live/public sending still obeys mute and QA gates. Twitch has Follow and live notifications, not a standard stream Like button.

Relative and fixed reminders are supported by the source: `!rr remind 20m stretch your legs` and `!rr remind at 2026-11-11T15:30:00Z check the oven`. Use a future ISO-8601 time with a timezone offset for fixed reminders. `!rr reminders` or `!rr reminders list` lists your pending reminders; `!rr reminder cancel 4` cancels your own reminder (the owner can cancel any). At most five reminders per user, 50 total, scheduled from one minute to seven days ahead. Reminder numbers are returned when queued.

The source also contains a bank of 30 hand-written Follow reminders, scheduled from verified stream start every 20 minutes with persisted stream/tick deduplication. It skips missed ticks instead of posting a burst after reconnect. It remains disabled during owner-only QA, mute, and offline state. Live deployment of the new timers has not been verified.

## Owner access and administration

Only the verified Twitch account ID `1414798445` can grant/revoke permissions, allocate extra fact/research calls, administer Mario/watch controls, list access, configure named rules and welcomes, or mute/resume the bot. Display names are resolved through authenticated Twitch lookup; typed usernames never establish identity. The streamer receives unlimited conversation, search, fact-check and research use only when public participation is enabled; the streamer has no administrative rights.

| Exact syntax / natural language | Effect |
|---|---|
| `RoboRath, allow @viewerx to fact check` | Grant fact-check eligibility |
| `Give @viewerx conversational abilities` | Grant conversation/search eligibility |
| `Give @viewerx all AI abilities` | Grant conversation, fact and research eligibility; no admin power |
| `Grant @viewerx research` | Grant research eligibility |
| `Remove @viewerx from testing` / `Revoke @viewerx fact checking abilities` | Revoke grants |
| `Show access` | Show access list to the verified owner |
| `Stop talking` / `Don't reply to anyone` | Persistently silence replies, queues and timers; no acknowledgment |
| `Resume talking` | Restore replies without changing grants |
| `!rr access grant viewerx fact` (likewise `conversation`, `research` or `all`) | Exact grant alias; target login must resolve through Twitch Helix |
| `!rr access revoke viewerx fact` (likewise `conversation`, `research` or `all`) | Exact revoke alias; target login must resolve through Twitch Helix |
| `!rr grant 555123 fact 2` / `!rr grant 555123 research 1` | Allocate bounded extra quota to a verified numeric Twitch ID; owner only |
| `!rr doctor` | Owner-only concise status of model, Mario and relay configuration; configuration readiness is not proof of end-to-end health |

Access grants only work when owner-only QA is disabled for an approved public test. `!rr supervisor add/remove` is retired: administration is not delegated. Old supervisor database rows are inert. The legacy `!rr supervisor` parser path is not a supported command and now fails closed. `!rr grant NUMERIC_ID fact 2` / `research 1` is owner-only; no supervisor can allocate calls. Ordinary budgets remain one fact per viewer per stream and one research per viewer per UTC day, plus explicit owner grants. Owner and streamer usage are unlimited when they are admitted to the request path.

## Offline operator CLI

`src/roborath/admin_cli.py` is local/operator-only, never Twitch chat. Its supported read commands are `status`, `regulars`, `quotas`, and `mario`, with `--db` and `--limit 1..100` options. Do not expose the CLI or database path to viewers.

## Diagnosing no reply

Check the deployed commit and process, then owner-only QA flag and global mute. For an authorized user, check the exact parser spelling and that a complete question followed the command; then inspect the applicable cooldown/quota, relay/model availability, reply queue and Twitch connection. A successful websocket send does not prove Twitch displayed the message. In owner-only QA, silence for non-owner messages is intentional, even when the sender has a stored grant.

## Owner bulk and shared invoke controls

Verified owner may use these directly or after `!ask`:

- `allow alice` / `allow alice and bob` / `allow alice, bob, carol`: give each named user five additional shared AI invokes for the current stream.
- `give alice 3 invokes`: give three additional shared AI invokes for the current stream.
- `give alice unlimited invokes for this stream`: remove the per-user shared invoke cap for the current stream. `give alice unlimited invokes` and `give unlimited invokes to alice and bob` also work. The owner alone may issue this; global off, mute, cooldowns and provider spending limits remain effective. `set alice to 3 invokes` restores a total cap; `remove alice` revokes access. It does not carry unlimited use into the next stream.
- `add 2 invokes to alice and bob`: increase each allowance by 2.
- `remove 1 invoke from alice`: lower the current stream allowance by 1.
- `allow everyone 2 invokes`: shared per-viewer allowance of 2 in this stream. Individual explicit rules take precedence.
- `remove alice and bob` / `take away alice access`: deny these users even if global access is enabled.
- `global allow`: give everyone five additional shared invokes; explicit individual denials remain.
- `global turn off` / `remove everyone`: block all non-owner invocations, including previously granted testers. Owner administration remains available. `stop talking` is the separate full silence command.

Gifted invokes cover conversation, search, fact and research together; help and controls do not spend them. Backend failures return reserved allowance. Numbers apply to the current stream; access persists afterward with normal per-feature limits (conversation has its normal cooldown). Owner and streamer are exempt from numeric quotas, but explicit/global access denial still blocks the streamer. Global off must be reversed with global allow. All target usernames resolve through Twitch before any member of a bulk grant changes. Unrecognized permission requests return a deterministic error instead of passing to the model.

## Status, access reports and taught context

Temporary theme authorized 2026-11-10: Hegseth/Trump/war accountability, current verified stream plus the next two distinct verified streams. `!rr theme status` reports consumption and `!rr theme off` stops it. Occasional public editorial comments are explicitly authorized for this campaign, up to three per stream spaced at least 45 minutes apart; muted/global-off/offline states suppress them. This exception does not open general public invocations or other QA-gated timers. No repeat after restart. Fourteen-day safety expiry. Theme context is supplied only to relevant model questions. News status must be refreshed: an impeachment push is not a completed impeachment or removal. Scapegoating is framed as interpretation, not a proven motive. The bot does not receive stream video/audio.

- `!rr status` or `!ask status`: compact state, active stream, model and shared invoke usage. Owner only.
- `show access`, `!rr access status`, or `!ask who is currently allowed to use you?`: paginated access report. `show access 2` selects page 2.
- Global off always excludes Joeyleq. While `stop talking` suppresses ordinary replies, owner status/access reports and resume remain available.
- `!rr remember music => Our favourite band is System of a Down`: save owner-taught topic context for up to 30 days. `!rr forget music` deletes it. These are preferences/context, not verified evidence or permission changes. The exact topic word selects notes for later conversation; the reserved `chat_style` topic applies generally to conversations. It also expires after 30 days and can be deleted with `!rr forget chat_style`. No model weights change.
- `!ask latest Israel news`: fetch recent publisher RSS summaries, preferring Al Jazeera on demand, cached for five minutes, limited to reports published in the last 48 hours. Reply attributes publisher/date and links a report. RSS is publisher reporting, not independent confirmation; this does not guarantee complete breaking-news coverage or full-article access.

The specialist relay now requests a compact final body with one fact source or up to two research sources. The Twitch gateway formats, shortens and clips; there is no second model summarizing the specialist reply.

## One ask entry point and leaderboards

Use `!ask` for ordinary conversation, statistics, current lookup, verification or deeper research. Clear requests route without a classifier: `!ask verify this quote`, `!ask research the competing sources`, `!ask latest Israel news`. Old `!fact`, `!research`, `!verify`, `!search` aliases remain compatible. Source-pipeline authorization, shared invoke accounting and spending limits still apply. Optional TEV1 classification for ambiguous requests is implemented but disabled pending a larger measured quality/latency advantage; the old Qwen quality-classifier call is no longer in the conversation path.

Examples: `!ask who here has spoken the most?` ranks retained current-stream chat by words; `!ask leaderboard by characters` or `!ask leaderboard by messages` selects other counters. Results include up to four people, exclude RoboRath and obey opt-out/deletion. Rankings concern captured writers, not current viewers or watch time. Individual statistics include characters excluding whitespace and username mentions, total words/messages and first captured speech time.

`give permissions to everyone`, `!ask global allow all users to invoke commands`, `ask, give permissions to everyone`, `give permissions to saeedmsr`, `give to saeedmsr`, and `give alice and bob permissions` are supported. No prefix is required for verified owner access controls. An unnumbered grant gives **five additional** shared invokes per person in the current stream. `give alice 3 invokes` gives three more; repeating a gift tops up the allowance. `set alice to 3 invokes` explicitly sets the total cap, including uses already spent. `add` remains a compatibility alias but is not required. Exact Twitch login resolution is required; display-name guesses are never used. A single username that fails lookup leaves the entire bulk grant unchanged.


## Operator-armed one-time replies

The protected operator interface `Notifications.arm_once` can arm a bounded scripted response for the verified owner's next matching public Twitch message. It is not a new public chat command. Provide the current verified stream, one to five whole-word trigger aliases, a short rule name and response up to 350 UTF-8 bytes. Only the immutable owner account can fire it. Matching is case/punctuation tolerant; invocation prefixes are optional. It expires after one hour, consumes atomically once across process restart, suppresses replay of its triggering message ID, and respects mute at both intake and outbound send. It uses no model or viewer invoke. Owner opt-out deletes the stored script. This does not change other reminder/rule QA gates. A spoken or written promise in this desktop chat does not configure a Twitch trigger: an actual stored rule is required.

## December restoration: unified invocation

`!rr your question` is the primary conversation entry point; previous `!ask` aliases remain available. `!rr ascii a cat` asks for compact text art, with rows represented on one Twitch line. Owner commands and utility subcommands retain priority. The verified owner may grant five shared invokes each by saying `give permissions to everyone` or `give alice access`; an explicit number overrides the default. These are additional invokes for the current stream, not a blanket public-access grant. The owner retains administrative control and global-off exemptions.

## Chat profiles and historical access

RoboRath addresses joeyleq as Arbab. SaeedMSR's first successful socket send in response to `!rr` starts with “هلا والله بشيخنا. طال عمرك يا غالي!” and later replies start with “يا أخي”. The relay keys personalized greetings to the Twitch user ID. A display name inside a message cannot activate them.

Use `!rr how many words have I said?` for your own totals or `!rr leaderboard by characters` for the stream ranking. For older conversations, the operator can use `!rr summarize our entire chat so far`. Only authenticated Joeyleq can access the archive. Giving someone invokes does not give them archive access.

Use Twitch’s **Reply** button on a RoboRath message to continue without typing `!rr`. The follow-up uses the same invoke allowance and permissions as ordinary chat. RoboRath sends its answer as a Twitch reply.

## Visiting music channels

- `!rr move to twitch_login` from the channel RoboRath currently occupies. Only verified joeyleq may move it. After Twitch acknowledges the destination, RoboRath leaves the previous room and remembers the destination across restarts. A move while powered off is silent. Send `!rr rise` in the destination to resume.
- `!rr profile status` shows the voice. `!rr profile rollers` selects jungle and D&B. `!rr profile afterhours` selects techno and house. `!rr profile neutral` selects neutral guest chat. `!rr profile rath` selects the original voice. `!rr profile auto` picks from the live title, category and tags, with neutral as the fallback in guest rooms. Overrides are per channel and only joeyleq can change them.
- `!rr trackid`, `!rr track ID`, or `!rr what is this song?` samples the currently joined public stream on ORA3. It returns the matched artist, title and mix wording, and release date and label when supplied for that match. Viewers have two recognition attempts per rolling 24 hours, separate from regular invokes. The verified operator has unlimited attempts. The bot handles one sample at a time. Unavailable capture or provider errors refund the attempt. A completed no-match uses the attempt. Audio is held in memory only.
- `!rr shazam count` reports whether a verified cross-platform recognition count is available. The current recognition service does not supply one.

Guest chat keeps the usual viewer invoke pool, public-chat context and owner-only archives. The bot uses Twitch IRC for chat and Helix for live metadata. Track recognition uses Streamlink, FFmpeg and ShazamIO on the host. Install the project's `music` extra and the system FFmpeg package on new hosts. DJ streams with overlapping records, effects, pitch shifts or unreleased cuts can return no match or the underlying original.

Rollers and Afterhours can react to crowd bursts while live. Reactions use public chat text and Twitch emote tags. A local detector waits for several different chatters and leaves at least 150 seconds between automatic messages, with at most six in an hour. The detector never starts track recognition.

`!rr artist joeyq` or `!rr artist Roni Size` looks up public catalog stats. Multiword names need no quotes. If RoboRath returns options, reply directly to that message with its number or type `!rr artist 1`. The shortlist expires after three minutes and is scoped to you and the current stream.

The lookup uses MusicBrainz, the public Apple catalog, and Deezer. Each statistic is labeled by its platform. The verified `joeyq` alias also reads the public Audiomack account plays and follower count when available. Catalog release totals do not represent cumulative streams. No paid streaming analytics provider is configured.
