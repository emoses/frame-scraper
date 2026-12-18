# Frame Scraper

Use selenium to capture a screenshot of a home assistant dashboard, and then upload it as an Art Mode image to a Samsung Frame TV.

Many thanks to [@NickWateron](https://github.com/NickWaterton) for https://github.com/NickWaterton/samsung-tv-ws-api

## Requirements

You'll need go and docker to build

## Building

Run

```shell
make docker
```

to build the Go selenium app and two docker containers you need

## Configuration

Add a .env file in the root that looks like this:

```
FRAME_SCRAPER_URL=https://your.home.assistant.example
FRAME_SCRAPER_DASHBOARD_URL=lovelace/<my dashboard>?kiosk
FRAME_SCRAPER_USERNAME=<HA username>
FRAME_SCRAPER_PASSWORD=<HA password>
FRAME_IP=<The IP of you Frame TV>
TZ=America/Los_Angeles
```

Note that the `?kiosk` in the dashboard url enables [kiosk-mode](https://github.com/maykar/kiosk-mode) if you have it
installed.  It's not required but it will make your dashboard render without the surrounding frame, which is probably
what you want.

The Selenium browser's timezone will be whatever you specify in `TZ`, which may affect the rendering of some components.

### Waiters

After the dashboard loads, `hass-scraper-py` runs a list of *waiters* before it takes the screenshot. Use them to hold off
until slow cards have finished rendering. They run in the order listed.

| Name | Settings | What it does |
|---|---|---|
| `locator` | `selector`, `timeout_ms` (optional) | Waits until the first element matching a [Playwright selector](https://playwright.dev/python/docs/locators) is visible. |
| `daylight-calendar` | `timeout_ms` (15000), `settle_ms` (500) | Waits until every [daylight-calendar-card](https://github.com/superdingo101/daylight-calendar-card) on the page has fetched fresh events from Home Assistant. The card draws cached events right away, so a `locator` waiter alone can capture stale events. This reads the card's internal state, so a card update could break it. |
| `delay` | `ms` (1000) | Waits a fixed time. |

Every waiter also takes `optional`. If an optional waiter times out, the scraper logs a warning and takes the
screenshot anyway; if a required one times out, the scrape fails. `daylight-calendar` is optional by default; the others
are required.

Waiters can be set in three places:

- **`config.toml`**: one `[[scraper.waiters]]` table per waiter.

  ```toml
  [[scraper.waiters]]
  type = "locator"
  selector = ".event"

  [[scraper.waiters]]
  type = "daylight-calendar"
  timeout_ms = 20000
  ```

- **`FRAME_SCRAPER_WAITERS`**: either waiter names separated by commas, using their default settings
  (`daylight-calendar,delay`), or a JSON list with settings
  (`[{"type":"locator","selector":".event","optional":true}]`). Use JSON if a CSS selector contains a comma. When this
  is set, it replaces the `config.toml` list.
- **`FRAME_SCRAPER_WAIT_FOR_LOCATOR`**: a selector for a required `locator` waiter, which runs before any others.

The standalone `scraper.py` command reads only the environment variables. The main app also reads `config.toml`. It
checks the waiter settings at startup, so a typo or unknown setting stops it with an error.

To add a waiter, write a function in `hass-scraper-py/waiters.py` decorated with `@register("name")`. Its keyword
arguments become the waiter's settings. It returns a tuple of the async wait function (which takes the Playwright
`Page`) and whether the waiter is optional by default.

## Run

Run

```shell
./scrape.sh
```
