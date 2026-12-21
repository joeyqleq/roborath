# Multi-platform runtime

The private dashboard writes typed settings to the existing SQLite database on ORA3. A separate systemd worker supervises Discord and WhatsApp, with hot reload, bounded retries and platform-specific credentials protected by filesystem permissions. Twitch moves use Helix identity resolution followed by IRC JOIN, confirmation through ROOMSTATE and PART from the previous channel. Each platform has a distinct room namespace. The inference ledger is shared.

- Twitch uses the existing public transcript capture and current stream's invoke quotas.
- Discord uses an official bot identity, channel and DM allowlists, optionally user-installed slash commands, and daily viewer allowances. Channel content access requires the appropriate Discord intent and permissions.
- WhatsApp uses the personal third-party agent polling API, scoped to its creator's conversation with the agent. It has no access to external contacts, groups or a personal inbox.
- Proactivity is driven by received messages, per-profile activity settings, cooldowns, speaker count and recurring topical history. DMs can use a one-speaker minimum. Unsolicited replies use short context and room-scoped reservation records.
- Social dialogue is retained for up to 30 days. Opt-out erases stored conversation data for that speaker in the room. Sensitive opted-in adult exchanges are excluded from ordinary dialogue history.
- No public chat input can alter platform credentials, create executable tools or grant administrative rights.

## Reviewed implementations

[QwenPaw](https://github.com/agentscope-ai/QwenPaw) — reviewed channel manager and base channel lifecycle, Discord driver and console schema at commit b00e36b07a8c96d7ec9053bf9efcf50ee7e7bde9. Adapted the ideas of a separate verified sender identity, channel-scoped conversation and reply target, and structured dashboard configuration.

[ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw/tree/master) — reviewed Discord channel ACLs, WhatsApp transport alternatives and channel onboarding at commit ec7b5fa17b2207b8c56636d145d59463837b4eb0. Adapted explicit room and peer boundaries, channel lifecycle and typed connection controls. The existing Python bridge implements the runtime directly to preserve Twitch's owner controls, counters and archives.

## Testing

All transport tests use synthetic local events. A successful model or transport mock does not establish authorization on a third-party account. Verify actual Discord and WhatsApp identity/permissions after connecting them.
