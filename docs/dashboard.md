# RoboRath control room

The owner dashboard reads the bot's SQLite database and provides active-room profile selection, reply pause and resume, viewer access, feature switches, and captured-session analytics.

Set `ROBORATH_DASHBOARD_TOKEN` in a private environment file and run `python src/roborath/dashboard.py` on the same machine as the bot. The server listens only on `127.0.0.1:8730`. The browser username is `owner` and the password is the configured dashboard token. For a remote instance, forward port 8730 with `ssh -L 8730:127.0.0.1:8730 ora3`.

On ORA3 the service is `roborath-dashboard`. Run `ssh ora3 'sudo -n cat /etc/roborath-dashboard.env'` in your own terminal to retrieve the generated password. Keep the SSH tunnel running while using the dashboard.

## Modules

The built-in modules appear in the dashboard and can be toggled independently. Each entry in `src/roborath/operator_settings.py` has a stable key and display label. To add executable functionality, add the Python implementation and check its enable flag at the feature entry point. The dashboard applies settings to that registry. Create or edit a named voice under **Custom profiles**, then select it for the active channel. Use the same name to update its voice notes. Runtime profiles are selected per channel.

The dashboard uses an original retro arcade style. Its controls borrow common patterns from the products in the [bot comparison](bot-comparison.md).

## Market context

`!rr ta-35` fetches a delayed public quote. Rath adds the same dated quote to regional conversations when available. The index movement alone cannot predict war. The public Yahoo chart feed may be unavailable or stale. The exchange publishes an official [TA-35 index page](https://market.tase.co.il/en/market_data/index/142) and offers [licensed data services](https://www.tase.co.il/en/content/products_lobby/data_services).
