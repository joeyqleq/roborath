# WhatsApp personal agent

This transport uses the WhatsApp Agent Platform API. It handles text in the
agent creator's private conversation. It cannot read other chats or groups or
send to arbitrary contacts. Availability depends on WhatsApp's rollout.

## Setup

In WhatsApp, open **Settings → Agents → Add an agent**, enter a name and tap
**Add**. Open the agent chat, then **Chat info → API key**. Enter the key in
**Connections → WhatsApp** API key field in the RoboRath dashboard. Save it
there, then enable the **whatsapp:personal** room in **Rooms**. Keep the key private.
If Agents is absent, check the current app and availability for your account.
If WhatsApp is uninstalled or the key is rotated, generate and enter a new key.

WhatsApp says third-party agent conversations are not end-to-end encrypted.
Avoid sending secrets or sensitive material. The token grants access to the
agent's updates and sending capability.

## Transport contract

`await run(token, receive, status, state)` runs until cancelled. The caller
owns the task lifecycle and should cancel and await it before replacing the
credential. `status(text)` receives generic messages. The mutable string
mapping `state` stores credential-scoped cursor, activation time, sender
fingerprint and a bounded set of message fingerprints. The caller must persist
changes durably. The token itself is never stored in this mapping.

The first run reads from offset zero to establish a cursor and discards
messages with timestamps at or before the activation second. This can discard
a message sent during that same second. Subsequent runs resume the saved cursor.
Only text messages with a valid platform sender and message ID are dispatched.
The platform restricts the agent conversation to its creator. The adapter pins
the first eligible sender's fingerprint and rejects conflicting senders. It
cannot independently establish the creator's identity from the token.
Changing the account identifier requires clearing that credential's state.

The callback receives `("personal", "creator", message_id, text, send)` and
keyword flags `direct=True, addressed=True, reply_to_bot=…,
adult_room=False, room_name="WhatsApp"`. The reply flag is true when the
quoted message identifies the same agent as the update entry. The send callback accepts a text
answer of up to 4096 characters and returns None after an HTTP success with a
message ID. It raises on rejection or an unverified response. Acceptance does
not establish delivery. No automatic send retry is performed because a timeout
can leave delivery uncertain. The callback should be used while the transport
is running. Poll errors back off, and requests are rate limited locally. A 204 keeps
the same offset. Rate limits honor a bounded numeric Retry-After when present.
A replaced poll waits before retrying. Run only one poller per token.

Cursor advancement follows successful callback completion. A crash or failure
between external effects and durable state persistence can cause replay. The
consumer should deduplicate message IDs durably where possible. The adapter
retains 256 recent fingerprints. Media and receipts are outside the transport's scope. The shared conversation planner can interject in response to an incoming chat event when the selected room activity and direct-message mode permit it.

## References

- [WhatsApp Help Center](https://faq.whatsapp.com/1022679690578731/)
- [WhatsApp Agent Platform Developer Manual](https://www.whatsapp.com/developer/WhatsApp-Agent-Platform-Developer-Manual.pdf)
- [Manual copy, version 1, August 25, 2026](https://www.scribd.com/document/1094205483/780673921-1069344625497026-4424559172353740535-n-pdf)
- [Independent implementation example](https://github.com/Elimeshi1/Whagent)

Protocol cross-check used the public whagent 0.1.0 client and models. This is an independent implementation. No live API call was made.
