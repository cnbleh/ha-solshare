"""Constants for the Allume SolShare integration."""

DOMAIN = "solshare"
CONF_PROPERTY_ID = "property_id"

# ── Options (exposed to the user via the options flow) ───────────────────────
CONF_SCAN_INTERVAL = "scan_interval"
CONF_BACKFILL_DAYS = "backfill_days"

# The API serves the current (partial) hour live, so poll every 15 minutes.
DEFAULT_SCAN_INTERVAL = 900    # seconds
MIN_SCAN_INTERVAL = 300        # 5 min
MAX_SCAN_INTERVAL = 3600       # 1 h

# The API keeps ~90 days of hourly history. Backfill is only used the first
# time (when no statistics exist yet); after that the integration continues
# from the last stored hour.
DEFAULT_BACKFILL_DAYS = 90
MIN_BACKFILL_DAYS = 1
MAX_BACKFILL_DAYS = 90

# Every poll re-writes the most recent hours so the current partial hour and
# any late corrections from the API are picked up. Older hours are never touched.
REWRITE_HOURS = 3

# Once a day (and at startup) re-write the last RESYNC_DAYS instead, so data the
# SolShare servers fill in late (they sometimes go offline for days and then
# publish zeros or back-fill) still reaches the Energy dashboard.
RESYNC_DAYS = 7
RESYNC_INTERVAL_SECONDS = 24 * 3600

# Max span per snapshot request when catching up / backfilling.
FETCH_CHUNK_SECONDS = 7 * 24 * 3600

# ── Metrics ──────────────────────────────────────────────────────────────────
# key → (API field or None if derived, friendly name, unit, unit_class)
# Each metric gets an external long-term statistic "solshare:<property>_<key>"
# for the Energy dashboard, plus "today" and "last hour" sensors.
METRICS = {
    "solar_delivered":   ("solarDelivered",  "Solar delivered",   "kWh", "energy"),
    "solar_consumed":    ("solarConsumed",   "Solar consumed",    "kWh", "energy"),
    "solar_exported":    ("solarExported",   "Solar exported",    "kWh", "energy"),
    "energy_demand":     ("energyDemand",    "Energy demand",     "kWh", "energy"),
    "grid_import":       (None,              "Grid import",       "kWh", "energy"),
    "emissions_avoided": ("emissionReduced", "Emissions avoided", "kg",  "mass"),
}
