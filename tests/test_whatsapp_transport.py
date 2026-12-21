import asyncio
import json
import time
import unittest
from unittest.mock import patch

import httpx
import whatsapp_transport as wa


def payload(messages, offset=2):
    return {"object": "whatsapp_agent_platform", "entry": [{"id": "123",
        "changes": [{"field": "messages", "value": {"messaging_product": "whatsapp",
        "messages": messages, "statuses": []}}]}], "next_offset": offset}


def message(mid="wamid.abc", sender="user:123", timestamp="9999999999"):
    return {"from": sender, "id": mid, "type": "text", "timestamp": timestamp,
            "text": {"body": "hello"}}


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_send(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"messaging_product": "whatsapp",
                                             "messages": [{"id": "wamid.out"}]})
        async with httpx.AsyncClient(base_url=wa.BASE_URL + "/",
                                     transport=httpx.MockTransport(handler)) as client:
            await wa._sender(client, "user:123")("answer")
        self.assertEqual(str(requests[0].url), wa.BASE_URL + "/messages")
        self.assertEqual(json.loads(requests[0].content)["to"], "user:123")

    async def test_send_unverified(self):
        async with httpx.AsyncClient(base_url=wa.BASE_URL + "/", transport=httpx.MockTransport(
                lambda r: httpx.Response(200, json={}))) as client:
            with self.assertRaises(RuntimeError):
                await wa._sender(client, "user:123")("answer")

    async def test_poll_dispatch_and_cursor(self):
        state, received, requests = {}, [], []
        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json=payload([
                    message(timestamp="1"), message(), message(),
                    message(mid="bad", sender="user:123")]))
            return httpx.Response(204)
        real_client = httpx.AsyncClient
        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)
        async def receive(*args, **kwargs):
            received.append((args, kwargs))
        with patch.object(wa.httpx, "AsyncClient", client):
            task = asyncio.create_task(wa.run("secret", receive, lambda s: None, state))
            await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0][:4], ("personal", "creator", "wamid.abc", "hello"))
        self.assertTrue(any(k.endswith(":offset") and v == "2" for k, v in state.items()))
        self.assertNotIn("secret", str(state))
        self.assertEqual(requests[0].url.path, "/agent/v1/updates")

    def test_invalid_inputs(self):
        self.assertEqual(list(wa._messages(payload([message(sender="123"), None]))), [])
        with self.assertRaises(ValueError):
            list(wa._messages({"object": "other"}))

    def test_quoted_reply_identity(self):
        msg = message()
        msg["context"] = {"id": "wamid.previous", "from": "agent:123"}
        self.assertTrue(list(wa._messages(payload([msg])))[0][-1])
        msg["context"]["from"] = "agent:456"
        self.assertFalse(list(wa._messages(payload([msg])))[0][-1])

    def test_retry_after_bounds(self):
        self.assertEqual(wa._retry_delay(httpx.Response(429, headers={"Retry-After": "20"}), 1), 20)
        self.assertEqual(wa._retry_delay(httpx.Response(429, headers={"Retry-After": "999999"}), 1), 300)
        self.assertEqual(wa._retry_delay(httpx.Response(429, headers={"Retry-After": "invalid"}), 1), 5)

    async def test_empty_poll_preserves_offset(self):
        requests, received, state = [], [], {}
        done = asyncio.Event()
        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(204)
            return httpx.Response(200, json=payload([message()]))
        real_client = httpx.AsyncClient
        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)
        async def no_wait(self):
            await asyncio.sleep(0)
        async def receive(*args, **kwargs):
            received.append(args)
            done.set()
        with patch.object(wa.httpx, "AsyncClient", client), patch.object(wa._RateLimit, "wait", no_wait):
            task = asyncio.create_task(wa.run("secret", receive, lambda s: None, state))
            await asyncio.wait_for(done.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual([r.url.params["offset"] for r in requests[:2]], ["0", "0"])
        self.assertEqual(len(received), 1)

    async def test_mismatched_send_recipient(self):
        response = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.out"}],
                    "contacts": [{"wa_id": "user:456"}]}
        async with httpx.AsyncClient(base_url=wa.BASE_URL + "/", transport=httpx.MockTransport(
                lambda r: httpx.Response(200, json=response))) as client:
            with self.assertRaises(RuntimeError):
                await wa._sender(client, "user:123")("answer")
