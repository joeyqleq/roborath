# RoboRath

RoboRath is a Twitch chat assistant with optional Discord and WhatsApp identities, room-specific personalities and a private operator dashboard. It runs on ORA3 and retains a bounded 30-day public Twitch archive. The owner-only Mattermost specialist relay is a separate integration.

## Open the control room

Launch **RoboRath** from the desktop. It opens the private dashboard at [127.0.0.1:8730](http://127.0.0.1:8730/). See the [dashboard guide](docs/dashboard.md) for room moves, profiles, trigger words, access, analytics, market tools and connecting additional platforms.

Twitch uses the `!rr` prefix. The chat model defaults to LuceRouter's `uncensored/qwen4-35b-a3b`. Owner controls require the verified Twitch account joeyleq or the authenticated dashboard. See [commands](docs/commands.md).

## Develop and verify

Python 3.11 or later is required.

```sh
python3 -m pip install -e '.[dev]'
python3 -m compileall -q src/roborath
PYTHONPATH=src/roborath python3 -m pytest -q
PYTHONPATH=src/roborath python3 tests/test_bridge.py
PYTHONPATH=src/roborath python3 tests/test_irc_adapter.py
```

Keep environment credentials, connector keys and the private SQLite database out of Git. Production service state must be checked against the running ORA3 deployment.

## Documentation

- [Control room](docs/dashboard.md)
- [Commands, access and limits](docs/commands.md)
- [Multi-platform architecture](docs/channel-architecture.md)
- [Market context and TASE](docs/market.md)
- [Live state, backup and rollback](docs/deployment.md)
- [Operator analytics](docs/operator-analytics.md)
