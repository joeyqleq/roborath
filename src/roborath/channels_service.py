#!/usr/bin/env python3
"""Independent supervisor for the opt-in Discord and WhatsApp transports."""
import asyncio
import logging
import os
from pathlib import Path
import sqlite3
import time

import httpx

import discord_transport
import whatsapp_transport
from access_control import TestAccess
from artist import ArtistLookup
from market import MarketContext
from operator_settings import CursorStore, ensure_profiles, feature_enabled, get, health, read_secret
from room_runtime import Conversation, allowed_rooms, clean_expired
from router import Ledger, Router

LOG = logging.getLogger("roborath.channels")


class Runtime:
    def __init__(self):
        path = os.getenv("GT_TWITCH_DB", "/var/lib/gt-twitch/chat.sqlite3")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        ensure_profiles(self.db)
        self.db.commit()
        self.access = TestAccess(self.db, os.getenv("ROBORATH_OWNER_TWITCH_USER_ID", ""))
        self.http = httpx.AsyncClient(timeout=20)
        self.artists = ArtistLookup(self.http)
        self.market = MarketContext(self.http)
        self.router = None
        if os.getenv("ROBORATH_ROUTER_LEDGER") or os.getenv("LUCE_API_KEY") or any(os.getenv(p + "_API_KEY") and os.getenv(p + "_BASE_URL")
               for p in ("NVIDIA", "NEBIUS", "MERGE", "LUCE", "FREEMODEL")):
            self.router = Router(dict(os.environ), Ledger(
                os.getenv("ROBORATH_ROUTER_LEDGER", "/var/lib/roborath/spend.sqlite3"),
                daily_cap=float(os.getenv("ROBORATH_DAILY_MODEL_USD", "1")),
                stream_cap=float(os.getenv("ROBORATH_STREAM_MODEL_USD", "0.25"))))

    async def close(self):
        await self.http.aclose()
        if self.router:
            await self.router.http.aclose()
            self.router.ledger.db.close()
        self.db.close()


class Supervisor:
    def __init__(self, runtime):
        self.b = runtime
        self.db = runtime.db
        self.conversation = Conversation(runtime)
        self.tasks = {}
        self.configs = {}
        self.retry_at = {}
        self.delays = {}
        self.idle = set()
        self.started_at = {}
        self.market_task = None
        self.next_market = 0
        self.next_refresh = 0
        self.next_clean = 0
        self.next_heartbeat = 0

    def config(self, platform):
        if get(self.db, "enabled:" + platform) != "1":
            return None
        if platform == "whatsapp" and "personal" not in allowed_rooms(self.db, platform):
            return None
        token = read_secret(platform)
        if not token:
            return None
        return (token, get(self.db, "identity:" + platform),
                get(self.db, "discord_content", "0") == "1",
                get(self.db, "discord_slash", "1") == "1") if platform == "discord" else (
                    token, get(self.db, "identity:" + platform))

    async def transport(self, platform, config):
        async def receive(*args, **kwargs):
            # Gateway libraries may dispatch callbacks in separate tasks.
            if self.configs.get(platform) != config or get(self.db,"identity:"+platform) != config[1]:
                return
            await self.conversation.receive(platform, *args, **kwargs)

        def status(message):
            # Transport status strings are fixed literals. Never include exception text.
            health(self.db, platform, message)

        if platform == "discord":
            await discord_transport.run(config[0], receive, status,
                lambda: allowed_rooms(self.db, platform),
                message_content=config[2], slash=config[3])
        else:
            await whatsapp_transport.run(config[0], receive, status, CursorStore(self.db))

    async def stop_platform(self, platform):
        task = self.tasks.pop(platform, None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def tick(self, now=None):
        now = time.monotonic() if now is None else now
        for platform in ("discord", "whatsapp"):
            try:
                config = self.config(platform)
            except Exception as exc:
                config = None
                health(self.db, platform, "Unavailable", type(exc).__name__)
            if config != self.configs.get(platform):
                await self.stop_platform(platform)
                self.configs[platform] = config
                self.retry_at[platform] = 0
                self.delays[platform] = 1
            if not config:
                if platform not in self.idle:
                    health(self.db, platform, "Idle", "Disabled or connection not configured")
                    self.idle.add(platform)
                continue
            self.idle.discard(platform)
            task = self.tasks.get(platform)
            if task and not task.done() and now - self.started_at.get(platform, now) >= 60:
                self.delays[platform] = 1
            if task and task.done():
                self.tasks.pop(platform)
                if not task.cancelled():
                    task.exception()  # Retrieve without logging sensitive exception text.
                delay = self.delays.get(platform, 1)
                self.retry_at[platform] = now + delay
                self.delays[platform] = min(60, delay * 2)
                health(self.db, platform, "Retrying", "Transport stopped")
            if platform not in self.tasks and now >= self.retry_at.get(platform, 0):
                health(self.db, platform, "Starting")
                self.started_at[platform] = now
                self.tasks[platform] = asyncio.create_task(self.transport(platform, config))

        if now >= self.next_refresh:
            self.next_refresh = now + 5
            if self.b.router:
                try:
                    self.b.router.refresh(self.db)
                except Exception as exc:
                    LOG.warning("Router refresh failed: %s", type(exc).__name__)
        if now >= self.next_clean:
            self.next_clean = now + 3600
            try:
                clean_expired(self.db, time.time())
            except Exception as exc:
                LOG.warning("Cleanup failed: %s", type(exc).__name__)
        if self.market_task and self.market_task.done():
            try:
                self.market_task.result()
            except Exception as exc:
                LOG.warning("Market refresh failed: %s", type(exc).__name__)
            self.market_task = None
        if not feature_enabled(self.db, "market"):
            if self.market_task:
                self.market_task.cancel()
                await asyncio.gather(self.market_task, return_exceptions=True)
                self.market_task = None
        elif now >= self.next_market and not self.market_task:
            self.next_market = now + 600
            self.market_task = asyncio.create_task(self.b.market.persist(self.db))
        if now >= self.next_heartbeat:
            health(self.db, "channels", "Running")
            self.next_heartbeat = now + 15

    async def close(self):
        for platform in tuple(self.tasks):
            await self.stop_platform(platform)
        if self.market_task:
            self.market_task.cancel()
            await asyncio.gather(self.market_task, return_exceptions=True)


async def main():
    runtime = Runtime()
    supervisor = Supervisor(runtime)
    try:
        while True:
            await supervisor.tick()
            await asyncio.sleep(2)
    finally:
        await supervisor.close()
        await runtime.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("discord").setLevel(logging.WARNING)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
