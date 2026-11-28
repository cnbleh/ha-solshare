"""
Allume SolShare Home Assistant integration (v2).

How energy data is stored
-------------------------
The Energy dashboard reads *external long-term statistics* that this
integration writes directly, one row per hour, dated to the hour the energy
was actually used:

    solshare:<property_id>_solar_delivered   (Solar production)
    solshare:<property_id>_solar_exported    (Return to grid)
    solshare:<property_id>_grid_import       (Grid consumption = demand - solar consumed)
    solshare:<property_id>_solar_consumed, _energy_demand, _emissions_avoided

Each poll:
  1. Looks up the last stored hour of each statistic and continues the running
     total from there. Totals never restart from zero, so HA restarts and
     integration reloads cannot create spikes or negative bars.
  2. Re-writes only the last REWRITE_HOURS hours (the current partial hour and
     any late API corrections). Once a day, and at startup, it re-writes the
     last RESYNC_DAYS instead, because the SolShare servers sometimes go offline
     for days and fill the gap in later. Older hours are never touched.
  3. On first run (no statistics yet) backfills up to `backfill_days` (API keeps ~90).
  4. Reads the monthly allocation (fair-share) status for the allocation sensors.

API requests always start on an exact clock hour: the SolCentre API buckets
hourly windows from the `from` timestamp, so an unaligned `from` would return
windows like 09:55-10:55.

The sensors (today / last hour / this hour) are for dashboards and automations
only; they have no state_class and don't feed the Energy dashboard.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SolShareApiError, SolShareAuthError, SolShareClient
from .const import (
    CONF_BACKFILL_DAYS,
    CONF_PROPERTY_ID,
    CONF_SCAN_INTERVAL,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FETCH_CHUNK_SECONDS,
    METRICS,
    RESYNC_DAYS,
    RESYNC_INTERVAL_SECONDS,
    REWRITE_HOURS,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]
HOUR = timedelta(hours=1)


def statistic_id(property_id, key: str) -> str:
    """External statistic id for a metric, e.g. solshare:12345_grid_import."""
    return f"{DOMAIN}:{property_id}_{key}"


def metric_value(snap: dict, key: str) -> float | None:
    """Value of one metric in one hourly snapshot (grid import is derived)."""
    api_field = METRICS[key][0]
    if api_field is None:  # grid_import
        demand = _safe_float(snap, "energyDemand")
        consumed = _safe_float(snap, "solarConsumed")
        if demand is None or consumed is None:
            return None
        return max(0.0, demand - consumed)
    return _safe_float(snap, api_field)


def _metadata(property_id, key: str) -> StatisticMetaData:
    _, name, unit, unit_class = METRICS[key]
    return StatisticMetaData(
        has_mean=False,
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=f"SolShare {name}",
        source=DOMAIN,
        statistic_id=statistic_id(property_id, key),
        unit_of_measurement=unit,
        unit_class=unit_class,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up SolShare from a config entry."""
    client = SolShareClient(
        email=entry.data[CONF_EMAIL],
        password=entry.data[CONF_PASSWORD],
        session=async_get_clientsession(hass),
    )
    try:
        await client.authenticate()
    except SolShareAuthError as err:
        raise ConfigEntryAuthFailed(f"SolShare authentication failed: {err}") from err
    except SolShareApiError as err:
        raise ConfigEntryNotReady(f"Could not reach SolShare API: {err}") from err

    property_id = entry.data[CONF_PROPERTY_ID]
    scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    backfill_days = int(entry.options.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS))

    last_resync: datetime | None = None
    last_allocation: dict = {}

    async def last_rows(stat_id: str) -> list[dict]:
        result = await get_instance(hass).async_add_executor_job(
            get_last_statistics, hass, REWRITE_HOURS + 3, stat_id, False, {"sum"}
        )
        return result.get(stat_id, [])

    async def row_before(stat_id: str, before: datetime) -> dict | None:
        """Latest stored row starting before `before` (searching 3 days back)."""
        result = await get_instance(hass).async_add_executor_job(
            statistics_during_period, hass, before - timedelta(days=3), before,
            {stat_id}, "hour", None, {"sum"},
        )
        rows = result.get(stat_id, [])
        return max(rows, key=lambda r: r["start"]) if rows else None

    async def fetch(from_dt: datetime, to_dt: datetime) -> dict[datetime, dict]:
        """Fetch hourly snapshots in [from_dt, to_dt), keyed by hour start (UTC)."""
        out: dict[datetime, dict] = {}
        start = int(from_dt.timestamp())
        end_ts = int(to_dt.timestamp())
        while start < end_ts:
            end = min(start + FETCH_CHUNK_SECONDS, end_ts)
            for snap in await client.get_snapshots(property_id, from_ts=start, to_ts=end):
                hour = _parse_hour_start(snap.get("startAt"))
                if hour is not None:
                    out[hour] = snap
            start = end
        return dict(sorted(out.items()))

    async def async_update_data() -> dict:
        nonlocal last_resync, last_allocation
        now = dt_util.utcnow()
        hour_now = now.replace(minute=0, second=0, microsecond=0)
        resync = last_resync is None or (now - last_resync).total_seconds() >= RESYNC_INTERVAL_SECONDS
        rewrite_from = hour_now - (timedelta(days=RESYNC_DAYS) if resync else timedelta(hours=REWRITE_HOURS))
        midnight = dt_util.start_of_local_day().astimezone(timezone.utc)

        # 1. Where does each statistic continue from? (hour to start writing, running sum)
        bases: dict[str, tuple[datetime, float]] = {}
        for key in METRICS:
            stat_id = statistic_id(property_id, key)
            rows = await last_rows(stat_id)
            older = [r for r in rows if r["start"] < rewrite_from.timestamp()]
            if not older and rows and resync:
                found = await row_before(stat_id, rewrite_from)
                # No row just before the 7-day window (long gap): fall back to the
                # normal short rewrite rather than rebuilding totals from zero.
                older = [found] if found else [
                    r for r in rows
                    if r["start"] < (hour_now - timedelta(hours=REWRITE_HOURS)).timestamp()
                ]
            if older:
                base = max(older, key=lambda r: r["start"])
                bases[key] = (
                    datetime.fromtimestamp(base["start"], timezone.utc) + HOUR,
                    float(base.get("sum") or 0.0),
                )
            elif rows:
                # Only very recent rows exist: rebuild them all from zero.
                first = min(r["start"] for r in rows)
                bases[key] = (datetime.fromtimestamp(first, timezone.utc), 0.0)
            else:
                bases[key] = (hour_now - timedelta(days=backfill_days), 0.0)
                _LOGGER.info(
                    "SolShare: no statistics for %s yet, backfilling %d days",
                    key, backfill_days,
                )

        # 2. Fetch everything needed (aligned to whole hours).
        fetch_from = min(min(b[0] for b in bases.values()), midnight)
        try:
            snaps = await fetch(fetch_from, hour_now + HOUR)
        except SolShareAuthError as err:
            raise ConfigEntryAuthFailed(f"SolShare auth rejected: {err}") from err
        except SolShareApiError as err:
            raise UpdateFailed(f"SolShare API error: {err}") from err

        # 3. Write statistics, continuing each running total from its base.
        for key, (start, running) in bases.items():
            rows: list[StatisticData] = []
            for hour, snap in snaps.items():
                if hour < start:
                    continue
                value = metric_value(snap, key)
                if value is None:
                    continue
                running = round(running + value, 4)
                rows.append(StatisticData(start=hour, state=running, sum=running))
            if rows:
                async_add_external_statistics(hass, _metadata(property_id, key), rows)

        if resync:
            last_resync = now
            _LOGGER.debug("SolShare: re-synced the last %d days", RESYNC_DAYS)

        # 4. Values for the sensors.
        today = {
            key: round(
                sum(metric_value(s, key) or 0.0 for h, s in snaps.items() if h >= midnight), 3
            )
            for key in METRICS
        }
        complete = [h for h in snaps if h + HOUR <= now]
        last_hour_start = max(complete) if complete else None
        last_hour = (
            {key: metric_value(snaps[last_hour_start], key) for key in METRICS}
            if last_hour_start
            else {}
        )
        current = snaps.get(hour_now)
        this_hour = {key: metric_value(current, key) for key in METRICS} if current else {}

        # 5. Monthly allocation (fair-share) status. Best effort: if this call
        #    fails, keep the last known value instead of failing the whole update.
        try:
            last_allocation = await client.get_allocation(property_id) or last_allocation
        except SolShareAuthError as err:
            raise ConfigEntryAuthFailed(f"SolShare auth rejected: {err}") from err
        except SolShareApiError as err:
            _LOGGER.debug("SolShare: allocation unavailable (%s); keeping last value", err)

        return {
            "today": today,
            "last_hour": last_hour,
            "last_hour_start": last_hour_start,
            "this_hour": this_hour,
            "allocation": last_allocation,
            "updated": now,
        }

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name="SolShare",
        update_method=async_update_data,
        update_interval=timedelta(seconds=scan_interval),
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"coordinator": coordinator}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok


# ── Helpers ──────────────────────────────────────────────────────────────────

def _safe_float(d: dict, key: str) -> float | None:
    val = d.get(key)
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_hour_start(val) -> datetime | None:
    """Parse a snapshot startAt to an aware-UTC datetime on the hour."""
    if val is None:
        return None
    try:
        if isinstance(val, (int, float)):
            dt = datetime.fromtimestamp(float(val), tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
