# Market context

The bot uses Yahoo Finance's public chart endpoint as a best-effort delayed
source. The panel covers TA-35, TA-90, TA Banks-5, S&P 500 and USD/ILS. The
last quote is compared with the preceding 1, 5 and 20 available daily closes.
The latest session may be incomplete. Different markets have different
trading calendars and timestamps, so these windows are not synchronized.
USD/ILS is shekels per US dollar. A rise means the dollar strengthened
against the shekel over the stated window.

The fetch rejects mismatched symbols, invalid prices, timestamps more than
seven days old or over five minutes in the future. Successful panels cache
for ten minutes and total failures for one minute. Missing instruments are
identified in the report. Yahoo can rate-limit or change its unofficial
endpoint. No availability guarantee or real-time access is assumed.

## Official data

[TASE Data Services](https://www.tase.co.il/en/content/products_lobby/data_services)
describes Data Hub access to current, end-of-day and historical data.
[Subscription and access](https://www.tase.co.il/en/content/products_lobby/data_services_hub/)
explains registration and product selection. The
[2026 price list](https://content.tase.co.il/media/4imn13pz/2001_api_pricelist_2026_eng.pdf)
lists free internal-use products alongside paid products. Confirm the
applicable redistribution license before posting exchange data publicly.
[TASE historical data guidance](https://www.tase.co.il/en/support-page/?questionCode=inv303)
describes free per-instrument historical downloads and limitations.
No authenticated Data Hub integration is configured because a verified
product-specific API contract and authorized credentials are unavailable.

## Research use

Compare local large and smaller companies, banks, the US benchmark and
currency over a defined event window. Collect pre-event observations and
compare with normal volatility, global moves and other contemporaneous
events. For a formal event study, align trading calendars and timestamps,
choose an estimation window and estimate abnormal returns with uncertainty.
Record the event source and timing independently. Market movements alone
cannot establish a political motive, predict war or elections, or prove
that an event caused a price change.

Yahoo instrument pages
[TA-35](https://finance.yahoo.com/quote/TA35.TA/),
[TA-90](https://finance.yahoo.com/quote/TA90.TA/),
[TA Banks-5](https://finance.yahoo.com/quote/TA-BANKS.TA/),
[S&P 500](https://finance.yahoo.com/quote/%5EGSPC/),
[USD/ILS](https://finance.yahoo.com/quote/ILS%3DX/).

## Chat, persistence and event windows

`chat(1|5|20)` reports the selected number of preceding daily sessions,
with each observation's month and day. Output is capped at 270 UTF-8 bytes.
`context()` provides a shorter daily observation capped at 118 bytes.
`persist(db)` replaces the contents of `rr_market_cache` with the current
available panel. Prices, timestamps and check times are stored as values and
UTC epoch seconds respectively. The daily, weekly and monthly fields contain
percentage changes against 1, 5 and 20 preceding daily closes. Missing
changes are SQL NULL. A failed refresh clears stale cached rows.

`study(date)` fetches two years of daily closes independently of the quote
panel. Each returned tuple contains the instrument label, first observed
session on or after the requested date, previous-five-session return,
event-session return and next-five-session return. The previous return ends
at the session immediately before the event session. The event return runs
from that prior close to the event close. The next return runs from the event
close through the fifth subsequent close. Insufficient windows are NULL
(Python None). Dates outside observed coverage and stale histories are omitted.

The study excludes the current local calendar date conservatively, even when
a market has already closed. It uses Jerusalem dates for TASE, New York dates
for the S&P 500 and UTC for FX. It treats gaps over seven calendar days as
potential missing data and declines affected returns. Smaller gaps may still
contain missing sessions. Dates alone cannot establish whether an event
occurred before or after a close. Check exchange calendars, data completeness,
event timestamps and other news before interpreting results. Each market's
first session can differ. These are descriptive returns without a causal
estimate or statistical significance test.

## Private TASE historical import

In the dashboard's Markets section, select the matching index and import its
English CSV or TSV historical export. Use the official index page for
[TA-35](https://market.tase.co.il/en/market_data/index/142/historical_data),
[TA-90](https://market.tase.co.il/en/market_data/index/143/historical_data), or
[TA Banks-5](https://market.tase.co.il/en/market_data/index/164/historical_data).
Select End of Day and the desired period, apply the filter, and download the
file. The [historical data FAQ](https://www.tase.co.il/en/support-page/?questionCode=inv303)
describes the available filters and downloads. Keep each upload to 56 KiB of
UTF-8 text. Select the index carefully because the data columns alone cannot
authenticate the index or the file's origin.

The importer accepts Date and Closing Index Price headers, plus Close or
Closing Price. It also accepts tab and semicolon separators, UTF-8 BOMs,
quoted thousands separators, and dates in DD/MM/YYYY, DD.MM.YYYY or YYYY-MM-DD
format. Each successful import replaces the selected index's private series.
Invalid dates, duplicate dates, nonpositive prices, unexpected columns and
future dates reject the entire import. Clear removes that index's series.
Private event studies use the imported closes and the same session-window
method described above. Imported data stays in a separate database table
and is never used for chat output. Source authenticity depends on the operator.

### Licensing and API access

[TASE's registration guidance](https://www.tase.co.il/en/support-page?questionCode=pau105)
limits website spreadsheet downloads to private use. Do not publish these
exports or their imported data in chat. The official
[Data Services page](https://www.tase.co.il/en/content/products_lobby/data_services)
describes Data Hub API access, product licensing and a burst limit of ten
requests per two seconds. The [API guide](https://content.tase.co.il/media/l5xjhjmz/2000_api_guide_eng.pdf)
documents registration, product approval, app credentials and an `apikey`
header in a test example for a different product. It does not establish a
production indices endpoint or response contract.

The [2026 price list](https://content.tase.co.il/media/4imn13pz/2001_api_pricelist_2026_eng.pdf)
lists current EoD indices at $150/month internal use, five years at $250/month
internal use, and ten years at $500/month internal or $1,000/month distribution,
excluding VAT. Distribution cells for current and five-year products are
blank. Free internal products are also listed. Confirm product scope and
permission for public chat with marketdatateam@tase.co.il. Technical questions
can go to apisupport@tase.co.il. No authenticated API is configured here.
