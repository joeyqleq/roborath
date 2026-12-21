"""Official Discord bot transport. The caller owns routing and authorization."""
import asyncio
import re

import httpx

API = "https://discord.com/api/v10"


def room_key(channel_id, sender_id, guild_id):
    return str(channel_id) if guild_id is not None else f"dm:{sender_id}"


def message_event(message, bot_id, allowed):
    """Return normalized event metadata, or None for untrusted/out-of-scope events."""
    author = message.author
    if (not bot_id or author.bot or getattr(message, "webhook_id", None)
            or getattr(message, "system", False)):
        return None
    # Discord system message types may include human authors.
    kind = getattr(message, "type", None)
    if kind is not None and getattr(kind, "value", kind) not in (0, 19):
        return None
    guild = getattr(message, "guild", None)
    channel_type = getattr(getattr(message.channel, "type", None), "value", None)
    if guild is None and channel_type != 1:
        return None  # Group DMs are not covered by a user DM opt-in.
    key = room_key(message.channel.id, author.id, getattr(guild, "id", None))
    if key not in allowed:
        return None
    text = getattr(message, "content", "") or ""
    if not text.strip():
        return None
    addressed = any(str(u.id) == str(bot_id) for u in getattr(message, "mentions", ()))
    if addressed:
        text = re.sub(rf"<@!?{re.escape(str(bot_id))}>", "", text).strip()
    ref = getattr(message, "reference", None)
    resolved = getattr(ref, "resolved", None)
    reply_to_bot = str(getattr(getattr(resolved, "author", None), "id", "")) == str(bot_id)
    return key, str(author.id), str(message.id), text, {
        "direct": guild is None, "addressed": addressed, "reply_to_bot": reply_to_bot,
        "adult_room": bool(getattr(message.channel, "is_nsfw", lambda: False)()),
        "room_name": getattr(message.channel, "name", "") or "",
    }


async def _send_chunks(send, answer, **kwargs):
    if not isinstance(answer, str) or not answer:
        raise ValueError("Discord response must be nonempty text")
    for start in range(0, len(answer), 1900):
        await send(answer[start:start + 1900], **kwargs)


async def run(token, receive, status, rooms, *, message_content=True, slash=False):
    """Run until cancelled. rooms() returns the current allowlist on each event."""
    import discord
    from discord import app_commands

    intents = discord.Intents.none()
    intents.guilds = True
    intents.guild_messages = True
    intents.dm_messages = True
    intents.message_content = message_content
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())
    tree = app_commands.CommandTree(client)

    @client.event
    async def on_ready():
        status("Discord connected")

    @client.event
    async def on_disconnect():
        status("Discord disconnected; reconnecting")

    @client.event
    async def on_message(message):
        event = message_event(message, getattr(client.user, "id", None), rooms())
        if event is None:
            return
        key, sender, mid, text, flags = event

        async def send(answer):
            async def deliver(chunk, **kwargs):
                await message.reply(chunk, **kwargs)
            await _send_chunks(deliver, answer, allowed_mentions=discord.AllowedMentions.none(),
                               mention_author=False)
        try:
            await receive(key, sender, mid, text, send, **flags)
        except Exception:
            status("Discord message handling failed")

    if slash:
        @tree.command(name="rr", description="Ask RoboRath")
        @app_commands.allowed_installs(guilds=True, users=True)
        @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
        async def rr(interaction: discord.Interaction, text: str):
            key = room_key(interaction.channel_id, interaction.user.id, interaction.guild_id)
            channel_type = getattr(getattr(interaction.channel, "type", None), "value", None)
            if (key not in rooms() or interaction.user.bot
                    or (interaction.guild_id is None and channel_type != 1)):
                await interaction.response.send_message("This room is not enabled.", ephemeral=True)
                return
            await interaction.response.defer(thinking=True)
            sent = False

            async def send(answer):
                nonlocal sent

                async def deliver(chunk, **kwargs):
                    nonlocal sent
                    if sent:
                        await interaction.followup.send(chunk, **kwargs)
                    else:
                        await interaction.edit_original_response(content=chunk, **kwargs)
                        sent = True
                await _send_chunks(deliver, answer, allowed_mentions=discord.AllowedMentions.none())
            try:
                await receive(key, str(interaction.user.id), str(interaction.id), "!rr " + text, send,
                              direct=interaction.guild_id is None, addressed=True, reply_to_bot=False,
                              adult_room=bool(getattr(interaction.channel, "is_nsfw", lambda: False)()),
                              room_name=getattr(interaction.channel, "name", "") or "")
            except Exception:
                status("Discord command handling failed")
            finally:
                if not sent:
                    try:
                        await interaction.delete_original_response()
                    except Exception:
                        pass

    try:
        await client.start(token)
    except asyncio.CancelledError:
        raise
    except Exception:
        raise RuntimeError("Discord connection failed; check bot configuration") from None
    finally:
        await client.close()


async def _request(token, method, path, payload=None):
    # Never propagate HTTP exceptions containing request headers or response bodies.
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(method, API + path,
                                            headers={"Authorization": "Bot " + token},
                                            json=payload)
            if not response.is_success:
                raise ValueError()
            return response.json()
    except Exception:
        raise RuntimeError("Discord API request failed") from None


async def discover(token):
    """List visible guild text channels and active threads for dashboard selection."""
    guilds = []
    after = None
    while True:
        suffix = f"&after={after}" if after else ""
        page = await _request(token, "GET", "/users/@me/guilds?limit=200" + suffix)
        guilds.extend(page)
        if len(page) < 200:
            break
        next_after = page[-1]["id"]
        if next_after == after:
            break
        after = next_after
    result = []
    for guild in guilds:
        gid = guild["id"]
        channels = await _request(token, "GET", f"/guilds/{gid}/channels")
        threads = await _request(token, "GET", f"/guilds/{gid}/threads/active")
        for channel in channels + threads.get("threads", []):
            if channel.get("type") in (0, 5, 10, 11, 12):
                result.append((str(channel["id"]), f'{guild["name"]} / {channel.get("name", channel["id"])}'))
    return result


async def register_rr(token, application_id):
    """Explicitly create/update only /rr globally. Never bulk replace commands."""
    if not str(application_id).isdigit():
        raise ValueError("Invalid Discord application ID")
    return await _request(token, "POST", f"/applications/{application_id}/commands", {
        "name": "rr", "description": "Ask RoboRath", "type": 1,
        "integration_types": [0, 1], "contexts": [0, 1, 2],
        "options": [{"type": 3, "name": "text", "description": "Your request", "required": True}],
    })
