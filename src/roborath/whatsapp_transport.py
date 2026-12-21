"""Outbound-only WhatsApp Agent Platform text transport."""
import asyncio
import hashlib
import json
import re
import time

import httpx

BASE_URL = "https://api.whatsapp.com/agent/v1"
_USER = re.compile(r"user:[0-9]+\Z")
_MAX_BODY = 1_048_576


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def _request(client, method, path, **kwargs):
    async with client.stream(method, path, **kwargs) as response:
        chunks = bytearray()
        async for chunk in response.aiter_bytes():
            chunks.extend(chunk)
            if len(chunks) > _MAX_BODY:
                raise ValueError("oversized response")
        headers = {}
        if "retry-after" in response.headers:
            headers["retry-after"] = response.headers["retry-after"]
        return httpx.Response(response.status_code, headers=headers, content=bytes(chunks))


def _payload(response):
    if len(response.content) > _MAX_BODY:
        raise ValueError("oversized response")
    value = response.json()
    if not isinstance(value, dict):
        raise ValueError("invalid response")
    return value


def _messages(payload):
    if payload.get("object") != "whatsapp_agent_platform":
        raise ValueError("invalid response")
    entries = payload.get("entry")
    if not isinstance(entries, list):
        raise ValueError("invalid response")
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
            raise ValueError("invalid response")
        for change in entry["changes"]:
            if not isinstance(change, dict):
                raise ValueError("invalid response")
            if change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict) or value.get("messaging_product") != "whatsapp":
                raise ValueError("invalid response")
            messages = value.get("messages")
            if not isinstance(messages, list):
                raise ValueError("invalid response")
            for msg in messages:
                if not isinstance(msg, dict) or msg.get("type") != "text":
                    continue
                sender, mid, body = msg.get("from"), msg.get("id"), msg.get("text")
                if (not isinstance(sender, str) or not _USER.fullmatch(sender)
                        or not isinstance(mid, str) or not mid.startswith("wamid.")
                        or len(mid) > 512 or len(mid) <= 6 or not isinstance(body, dict)):
                    continue
                body = body.get("body")
                if not isinstance(body, str) or not body.strip() or len(body) > 4096:
                    continue
                context = msg.get("context")
                agent_id = entry.get("id")
                reply_to_bot = (isinstance(agent_id, str) and agent_id.isascii()
                                and agent_id.isdecimal() and isinstance(context, dict)
                                and context.get("from") == "agent:" + agent_id
                                and isinstance(context.get("id"), str)
                                and context["id"].startswith("wamid."))
                yield sender, mid, body, msg.get("timestamp"), reply_to_bot


class _RateLimit:
    def __init__(self, interval):
        self.interval = interval
        self.last = None
        self.lock = asyncio.Lock()
        self.send_lock = asyncio.Lock()

    async def wait(self):
        async with self.lock:
            if self.last is not None:
                await asyncio.sleep(max(0, self.interval - (time.monotonic() - self.last)))
            self.last = time.monotonic()


def _sender(client, recipient, limiter=None):
    async def perform_send(answer):
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 4096:
            raise ValueError("WhatsApp text must contain 1 to 4096 characters")
        if limiter is not None:
            await limiter.wait()
        try:
            response = await _request(client, "POST", "/messages", json={
                "messaging_product": "whatsapp", "to": recipient,
                "type": "text", "text": {"body": answer},
            })
            if not 200 <= response.status_code < 300:
                raise RuntimeError("WhatsApp send rejected")
            data = _payload(response)
            ids = data.get("messages")
            if (data.get("messaging_product") != "whatsapp" or not isinstance(ids, list)
                    or not ids or not isinstance(ids[0], dict)
                    or not isinstance(ids[0].get("id"), str)
                    or not ids[0]["id"].startswith("wamid.") or len(ids[0]["id"]) <= 6):
                raise RuntimeError("WhatsApp send acceptance unverified")
            contacts = data.get("contacts")
            if contacts is not None and (not isinstance(contacts, list) or not contacts
                    or not isinstance(contacts[0], dict)
                    or contacts[0].get("wa_id") != recipient):
                raise RuntimeError("WhatsApp send acceptance unverified")
        except (httpx.HTTPError, ValueError):
            raise RuntimeError("WhatsApp send acceptance unverified") from None
    async def send(answer):
        if limiter is None:
            return await perform_send(answer)
        async with limiter.send_lock:
            return await perform_send(answer)
    return send


def _retry_delay(response, fallback):
    # Retry-After is optional. Bound untrusted values and avoid a tight 429 loop.
    value = response.headers.get("retry-after", "")
    if value.isascii() and value.isdecimal() and len(value) <= 6:
        return max(5, min(int(value), 300))
    return max(5, fallback)


async def run(token, receive, status, state):
    """Poll until cancelled. State must be a durable mutable str-to-str mapping."""
    if not isinstance(token, str) or not token.strip() or any(c in token for c in "\r\n"):
        status("WhatsApp token required")
        return
    prefix = "whatsapp:" + _digest(token) + ":"
    # An offset-less 204 has no cursor. Replay from zero once, discarding
    # messages predating this first activation, to establish a durable cursor.
    start_key = prefix + "started"
    if start_key not in state:
        state[start_key] = str(int(time.time()))
    try:
        started = int(state[start_key])
    except (ValueError, TypeError):
        raise ValueError("Invalid WhatsApp state") from None
    cursor_key, seen_key = prefix + "offset", prefix + "seen"
    try:
        seen = json.loads(state.get(seen_key, "[]"))
        if not isinstance(seen, list) or not all(isinstance(x, str) for x in seen):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Invalid WhatsApp state") from None
    delay = 1
    polls, sends = _RateLimit(4.1), _RateLimit(5.1)
    async with httpx.AsyncClient(base_url=BASE_URL + "/", headers={
        "Authorization": "Bearer " + token,
    }, timeout=httpx.Timeout(90, connect=10), follow_redirects=False) as client:
        while True:
            try:
                offset = state.get(cursor_key, "0")
                if not offset.isdecimal() or int(offset) > 2**63 - 1:
                    raise ValueError("invalid cursor")
                await polls.wait()
                response = await _request(client, "GET", "/updates", params={
                    "offset": offset, "timeout": 25, "limit": 50,
                })
                if response.status_code == 204:
                    status("WhatsApp connected")
                    delay = 1
                    await asyncio.sleep(0.3)
                    continue
                if response.status_code == 429:
                    status("WhatsApp rate limited")
                    await asyncio.sleep(_retry_delay(response, delay))
                    delay = min(delay * 2, 60)
                    continue
                if response.status_code == 409:
                    status("WhatsApp poll replaced; check for another connection")
                    await asyncio.sleep(60)
                    continue
                if response.status_code != 200:
                    status("WhatsApp API request rejected; check connection")
                    raise ValueError("poll rejected")
                data = _payload(response)
                nxt = data.get("next_offset")
                if type(nxt) is not int or not int(offset) <= nxt <= 2**63 - 1:
                    raise ValueError("invalid cursor")
                incoming = list(_messages(data))
                eligible = [(sender, mid, body, reply) for sender, mid, body, timestamp, reply in incoming
                            if isinstance(timestamp, str) and timestamp.isdecimal()
                            and int(timestamp) > started]
                senders = {_digest(sender) for sender, _, _, _ in eligible}
                sender_key = prefix + "sender"
                if len(senders) > 1 or (senders and sender_key in state
                                       and state[sender_key] not in senders):
                    raise ValueError("ambiguous sender")
                if senders and sender_key not in state:
                    state[sender_key] = next(iter(senders))
                status("WhatsApp connected")
                for sender, mid, body, timestamp, reply_to_bot in incoming:
                    # Only traffic at or after first activation is eligible.
                    if not isinstance(timestamp, str) or not timestamp.isdecimal():
                        continue
                    if int(timestamp) <= started:
                        continue
                    fingerprint = _digest(mid)
                    if fingerprint in seen:
                        continue
                    await receive("personal", "creator", mid, body, _sender(client, sender, sends),
                                  direct=True, addressed=True, reply_to_bot=reply_to_bot,
                                  adult_room=False, room_name="WhatsApp")
                    seen = (seen + [fingerprint])[-256:]
                    state[seen_key] = json.dumps(seen)
                state[cursor_key] = str(nxt)
                delay = 1
            except Exception:
                status("WhatsApp connection or delivery unavailable")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
