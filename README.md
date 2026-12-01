# Allume SolShare – Home Assistant Integration

A Home Assistant custom integration for **Allume Energy SolShare** apartments.
Pulls data from the same API as the SolCentre portal (`solcentre.allumeenergy.com`) —
no API key required, just your SolCentre email and password.

---

## About SolShare

[SolShare](https://allumeenergy.com/en-au/solshare) is an amazing Australian product from **Allume Energy**, a Melbourne company. It solves a problem that has kept apartment dwellers out of the solar boom for years: how do you share one rooftop solar system between lots of separately metered apartments?

SolShare is smart hardware that sits between the building's solar system and each apartment's existing meter. It shares the solar between every apartment and the common areas, sending energy to where it's being used in real time, then balancing it out so everyone gets their fair share each month. Allume describes it as "a world-first, Australian-made technology". Its customers save **34% on their electricity bills on average**, and it's now connected to **more than 13,000 apartments worldwide**. If you live in a SolShare building, it's one of the best things that's happened to apartment living.

> **This integration is unofficial.** It's a hobby project, not made, endorsed or supported by Allume Energy. It reads the same data you see in the SolCentre portal using your own login. For anything about your solar allocation, billing or the SolShare hardware, contact Allume directly; for problems with this integration, please open an issue here.

---

## Features

- **Restart-proof Energy Dashboard data** — hourly figures are written straight into Home Assistant's long-term statistics as *external statistics* (`solshare:<property>_*`), each dated to the hour it covers. Running totals always continue from the last stored hour, so restarts and reloads can't cause spikes or negative bars.
- **90 days of history on first install** — the API keeps about 90 days; it's loaded once, then the integration keeps it up to date.
- **Near-live** — polls every 15 minutes; the current hour fills in as it goes.
- **Self-correcting** — every poll re-writes the last 3 hours, and once a day (and at startup) the last 7 days, so data the SolShare servers publish late (they sometimes go offline for days) still reaches the dashboard.
- **Derived Grid Import** — `Energy Demand − Solar Consumed`, for the Energy Dashboard's grid slot.
- **Dashboard sensors** — today, this hour and last hour values, plus self-sufficiency and solar self-consumption percentages.
- **Monthly allocation status** — SolShare shares solar in proportion to each apartment's load, then balances it over the month so everyone gets their allowance. New sensors show whether you're on track for your share this month.
- **Reauth flow** — if your SolCentre password changes, HA prompts you to update it in place.
- **Local brand images** — integration icon bundled in-repo (requires HA 2026.3+).

---

## Requirements

- **Home Assistant 2026.3 or later** (for local brand images and modern config-flow APIs).
  Earlier versions may work but aren't tested.
- **Recorder integration enabled** (default in HA) — the Energy Dashboard data is stored there.
- An active SolCentre account with at least one property.

---

## Installation

### Option A — HACS (recommended)

1. In HACS, add this repo as a **custom repository** (category: *Integration*).
2. Install "Allume SolShare" from HACS.
3. Restart Home Assistant.
4. **Settings → Devices & Services → Add Integration → "Allume SolShare"**.
5. Enter your SolCentre email and password.

### Option B — manual

1. Copy the `custom_components/solshare/` folder from this repo into your Home
   Assistant config directory, so you end up with:

   ```
   config/
   └── custom_components/
       └── solshare/
           ├── __init__.py
           ├── api.py
           ├── config_flow.py
           ├── const.py
           ├── manifest.json
           ├── sensor.py
           ├── strings.json
           └── brand/
               ├── icon.png
               ├── icon@2x.png
               ├── logo.png
               └── logo@2x.png
   ```

2. Restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → "Allume SolShare"**.
4. Enter your SolCentre email and password.

If your account has one property it's selected automatically. If you have multiple,
you'll be asked to pick one.

---

## Configuration

After installation, click **Configure** on the integration card to tune:

| Option | Default | Range | Notes |
|---|---|---|---|
| Scan interval (seconds) | 900 | 300 – 3600 | The API serves the current hour live, so 15 minutes is a good balance. |
| Backfill days | 90 | 1 – 90 | History to load the **first** time only (the API keeps ~90 days). After that the integration continues from the last stored hour. |

Changes take effect immediately — the integration reloads when you save.

---

## Sensors

All sensors live on a single device ("Allume SolShare") per property. They're for
dashboards and automations — the Energy Dashboard uses the statistics described below.

| Sensor | Unit | Description |
|---|---|---|
| Solar Delivered / Consumed / Exported today | kWh | Solar allocated to you, used by you, and sent back to the grid, since local midnight |
| Energy Demand today | kWh | Everything your property used today |
| Grid Import today | kWh | `Energy Demand − Solar Consumed` |
| Emissions Avoided today | kg | CO₂ avoided |
| Self-sufficiency today | % | Share of your use that came from solar |
| Solar self-consumption today | % | Share of your solar allocation you used (rather than exported) |
| … (This Hour) | kWh | Solar delivered and demand so far in the current hour |
| … (Last Hour) | kWh | Solar delivered / consumed / exported, demand and grid import for the last complete hour |
| Allocation status | — | Your monthly fair-share status, e.g. "On track". While SolShare has no status yet (start of a month) it shows the availability instead, e.g. "Early" (attributes: raw status, month, period) |
| Allocation progress | % | How much of your expected share-to-date you've received |
| Allocation availability | — | Whether solar can currently be allocated to you, e.g. "Available" (attribute: reason) |
| Allocation updated | timestamp | When SolShare last updated the allocation |

> The allocation values come from SolCentre's `/allocation` endpoint. Values observed so far:
>
> | When | availability | status | progressPercent | observedAt |
> |---|---|---|---|---|
> | During the month | `available` | `on_track` | `100` | set |
> | Start of a new month (seen from 00:12 on 1 Dec 2026) | `early` | `null` | `null` | `null` |
>
> While availability is `early`, Allocation progress and Allocation updated show as unknown, because SolShare hasn't produced a figure yet. If you see other values, please open an issue so the docs can describe them.

### Long-term statistics (for the Energy Dashboard)

| Statistic | Use it for |
|---|---|
| `solshare:<property>_solar_delivered` | Solar production |
| `solshare:<property>_grid_import` | Grid consumption |
| `solshare:<property>_solar_exported` | Return to grid |
| `solshare:<property>_solar_consumed`, `_energy_demand`, `_emissions_avoided` | Extra history / custom graphs |

---

## Energy Dashboard setup

1. **Settings → Dashboards → Energy**
2. **Electricity grid → Add consumption** → **SolShare Grid import**
3. **Return to grid** → **SolShare Solar exported**
4. **Solar panels → Add solar production** → **SolShare Solar delivered**

These are statistics, not entities, so pick them by their "SolShare …" name.
On a fresh install you'll see up to 90 days of history straight away.

If you have your own sub-meter (e.g. a Shelly on your apartment circuits), add it
under **Individual devices** rather than as the grid — SolShare's figures cover the
whole metered supply.

---

## Reauthentication

If your SolCentre password changes or expires, the integration will stop polling
and Home Assistant will surface a **"Reauthentication needed"** prompt in
**Settings → Devices & Services**. Click it, enter your new password, and the
integration resumes — no need to delete and re-add.

---

## Troubleshooting

### Enable debug logging

Add to `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.solshare: debug
```

Then check **Settings → System → Logs** and filter for `solshare`.

### Upgrading from 1.x

Version 2 stores Energy Dashboard data as `solshare:…` statistics instead of the old
`total_increasing` sensors. After upgrading:

1. Point the Energy Dashboard at the new **SolShare …** statistics (see above).
2. Delete the old *Solar Consumed / Solar Delivered / Solar Exported / Energy Demand /
   Grid Import / Emissions Avoided* entities (they now show as unavailable), and clear
   their old statistics in **Developer tools → Statistics** if they show "issues".

### Two devices show up after an upgrade

If you reinstalled or upgraded from an older version, you may see a ghost device
alongside the real one. To clean up:

1. Delete any entities under the ghost device.
2. **Settings → Devices & Services → Allume SolShare → ⋮ → Reload**.
3. If the device persists, delete the integration entirely and re-add it.

### Energy Dashboard is empty after install

Check that the **Recorder** integration is enabled. Without it, HA has nowhere to
store long-term statistics.

### Reauth prompt isn't appearing

Force a reload: **Settings → Devices & Services → Allume SolShare → ⋮ → Reload**.
If the credentials are still wrong, HA should now fire the reauth flow.

---

## Changelog

- **2.2.1** — Start of month: SolShare returns availability `early` with no status or progress. Allocation status now shows "Early" instead of Unknown; documented the observed values.
- **2.2.0** — New monthly allocation (fair-share) sensors from the SolCentre `/allocation` endpoint: status, progress %, availability (+ reason) and last updated. Best effort: if that call fails, the energy data still updates.
- **2.1.0** — Once a day (and at startup) re-write the last 7 days, so solar data the SolShare servers publish late after an outage is picked up.
- **2.0.0** — Rewrite of the statistics handling. Energy Dashboard data is now written as external statistics (`solshare:<property>_*`), continuing from the last stored hour, so restarts no longer reset totals or re-import a shifted backfill (the cause of spikes and negative bars in 1.x). API requests are aligned to whole hours (the API buckets windows from `from`). Hours are dated at the hour they cover (reverts 1.3.1's shift, which put every bar an hour late). Polls every 15 min; backfills up to 90 days on first install; new today / this-hour / percentage sensors; old cumulative sensors removed.
- **1.3.1** — Fix off-by-one hour in historical-statistics backfill: each imported hour was dated at its start, causing every Energy Dashboard bar to land one slot too early and silently dropping the most recent backfilled hour. Stats are now dated at the end of the hour they cover, matching HA's `sum_at_(M+1) - sum_at_M = consumption_during_M` convention.
- **1.3.0** — Fix double-counted spike at install time: cumulative sensors now start at 0 on install and grow only from live polls, while historical data goes directly into long-term statistics for the Energy Dashboard. Raw sensor values no longer jump to the 7-day backfill sum on first install.
- **1.2.2** — Moved integration source under `custom_components/solshare/` for HACS-compliant layout; added `hacs.json`.
- **1.2.1** — README rewrite.
- **1.2.0** — Options flow for scan interval + backfill days; local brand images;
  sensor icons; historical statistics backfill to the Energy Dashboard; reauth flow;
  numerous correctness fixes.
- **1.0.0** — Initial release.

---

*Unofficial integration. Not affiliated with Allume Energy.*
