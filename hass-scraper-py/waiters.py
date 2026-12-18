"""Pluggable "waiters": steps run after the dashboard loads and before the screenshot.

Each waiter is set up from a spec: either a bare name ("daylight-calendar") or a
dict with a "type" key plus settings for that waiter, e.g.

    {"type": "locator", "selector": ".event", "timeout_ms": 20000}

Every waiter also accepts "optional" (bool). When an optional waiter times out,
a warning is logged and the scrape continues; a required one fails the scrape.

Where specs come from (see load_waiters):
  * FRAME_SCRAPER_WAIT_FOR_LOCATOR: shorthand for one required locator waiter,
    always run first.
  * FRAME_SCRAPER_WAITERS: either a JSON list of specs, or comma-separated bare
    names (e.g. "daylight-calendar,delay"). When set it replaces the config
    file list.
  * [[scraper.waiters]] tables in config.toml.
"""
import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

LOGGER = logging.getLogger(__name__)

WaitFn = Callable[[Page], Awaitable[None]]
WaiterSpec = str | dict[str, Any]


@dataclass
class Waiter:
    name: str
    fn: WaitFn
    optional: bool

    async def run(self, page: Page) -> None:
        LOGGER.debug("Running waiter %s", self.name)
        try:
            await self.fn(page)
        except PlaywrightTimeoutError:
            if not self.optional:
                raise
            LOGGER.warning("Waiter %s timed out; continuing, screenshot may be stale", self.name)


# Each factory takes the spec's settings as keyword arguments and returns
# (wait function, whether it is optional by default).
_REGISTRY: dict[str, Callable[..., tuple[WaitFn, bool]]] = {}


def register(name: str):
    def deco(factory: Callable[..., tuple[WaitFn, bool]]):
        _REGISTRY[name] = factory
        return factory
    return deco


@register("locator")
def _locator(selector: str, timeout_ms: float | None = None) -> tuple[WaitFn, bool]:
    """Wait until the first element matching a Playwright selector is visible."""
    async def wait(page: Page) -> None:
        await page.locator(selector).first.wait_for(timeout=timeout_ms)
    return wait, False


@register("delay")
def _delay(ms: float = 1000) -> tuple[WaitFn, bool]:
    """Sleep for a fixed time."""
    async def wait(page: Page) -> None:
        await page.wait_for_timeout(ms)
    return wait, False


# daylight-calendar-card renders events from its IndexedDB cache right away,
# then starts a network refresh. A locator waiter on event elements is
# satisfied by the cached render, so the screenshot can show stale events.
# This waits until every card on the page has finished at least one network
# fetch. It reads the card's private fields (_lastFetch, _fetching,
# _pendingEventRefreshAfterCurrentFetch), so a card update could break it; it
# is optional by default so a breakage only produces a warning.
# Checked against daylight-calendar-card v4.14.0.
_DAYLIGHT_REFRESHED_JS = """
() => {
  const cards = [];
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      const tag = el.tagName.toLowerCase();
      if (tag === 'daylight-calendar-card' || tag === 'skylight-calendar-card') cards.push(el);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
  if (cards.length === 0) return true;
  return cards.every(c => c._lastFetch && !c._fetching && !c._pendingEventRefreshAfterCurrentFetch);
}
"""


@register("daylight-calendar")
def _daylight_calendar(timeout_ms: float = 15000, settle_ms: float = 500) -> tuple[WaitFn, bool]:
    """Wait for daylight-calendar-card to finish refreshing events from Home Assistant."""
    async def wait(page: Page) -> None:
        await page.wait_for_function(_DAYLIGHT_REFRESHED_JS, timeout=timeout_ms, polling=250)
        # Give the card a moment to re-render with the fresh events.
        await page.wait_for_timeout(settle_ms)
    return wait, True


def build_waiter(spec: WaiterSpec) -> Waiter:
    if isinstance(spec, str):
        spec = {"type": spec}
    if not isinstance(spec, dict) or "type" not in spec:
        raise ValueError(f"Waiter spec must be a name or a table with a 'type' key: {spec!r}")
    params = dict(spec)
    name = params.pop("type")
    optional = params.pop("optional", None)
    factory = _REGISTRY.get(name)
    if factory is None:
        raise ValueError(f"Unknown waiter {name!r}; known waiters: {', '.join(sorted(_REGISTRY))}")
    try:
        fn, default_optional = factory(**params)
    except TypeError as e:
        raise ValueError(f"Bad settings for waiter {name!r}: {e}") from e
    return Waiter(name=name, fn=fn, optional=default_optional if optional is None else bool(optional))


def _specs_from_env(value: str) -> list[WaiterSpec]:
    value = value.strip()
    if value.startswith("["):
        specs = json.loads(value)
        if not isinstance(specs, list):
            raise ValueError("FRAME_SCRAPER_WAITERS JSON must be a list")
        return specs
    return [name.strip() for name in value.split(",") if name.strip()]


def load_waiters(config_specs: list[WaiterSpec] | None = None) -> list[Waiter]:
    """Build the waiter list from the env vars and the config file (see module docstring)."""
    specs: list[WaiterSpec] = []
    locator = os.getenv("FRAME_SCRAPER_WAIT_FOR_LOCATOR")
    if locator:
        specs.append({"type": "locator", "selector": locator})
    env_waiters = os.getenv("FRAME_SCRAPER_WAITERS")
    if env_waiters:
        specs.extend(_specs_from_env(env_waiters))
    elif config_specs:
        specs.extend(config_specs)
    return [build_waiter(s) for s in specs]
