"""
SolCentre API client for Allume Energy SolShare.

Confirmed endpoints:

  Base URL:   https://api.allumeenergy.com.au
  Login:      POST /v2/auth/customer-login
              Body: { "email": "...", "password": "..." }
              Returns: { "accessToken": "...", "user": { "id": <user id>, ... } }

  Properties: GET /v2/consumers/me/properties
              Returns: { ..., "properties": [{ "id": <property id>, "meterId": <meter id>, ... }] }

  Snapshots:  GET /v2/properties/{property_id}/snapshots?type=hourly&from={unix_ts}&to={unix_ts}
              Hourly windows are bucketed from `from`, so pass whole-hour timestamps.
              The current (partial) hour is included; ~90 days of history is kept.
              Returns: [{ "startAt", "endAt", "solarConsumed", "solarDelivered",
                          "solarExported", "energyDemand", "emissionReduced",
                          "emissionReducedUnit" }]

  Allocation: GET /v2/properties/{property_id}/allocation
              The monthly fair-share tracker. SolShare shares solar in proportion
              to each apartment's load, then balances over the month so everyone
              gets their allowance. Returns e.g.:
              { "month": "2026-11", "timezone": "Australia/Sydney", "from", "to",
                "availability": "available", "reason": null,
                "status": "on_track", "progressPercent": 100, "observedAt" }
"""

import logging
import time
import aiohttp

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://api.allumeenergy.com.au"
LOGIN_ENDPOINT = "/v2/auth/customer-login"
PROPERTIES_ENDPOINT = "/v2/consumers/me/properties"
SNAPSHOTS_ENDPOINT = "/v2/properties/{property_id}/snapshots"
ALLOCATION_ENDPOINT = "/v2/properties/{property_id}/allocation"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
_MAX_ERROR_BODY = 200


async def _error_body(resp: aiohttp.ClientResponse) -> str:
    """Read a truncated response body for inclusion in error messages."""
    try:
        text = await resp.text()
    except Exception:  # noqa: BLE001
        return ""
    return text if len(text) <= _MAX_ERROR_BODY else text[:_MAX_ERROR_BODY] + "…"


class SolShareApiError(Exception):
    """Raised when the API returns an error."""


class SolShareAuthError(SolShareApiError):
    """Raised when authentication fails."""


class SolShareClient:
    """Async HTTP client for the SolCentre / Allume Energy API."""

    def __init__(self, email: str, password: str, session: aiohttp.ClientSession):
        self._email = email
        self._password = password
        self._session = session
        self._token: str | None = None

    async def authenticate(self) -> None:
        """Obtain a bearer token from the Allume Energy API."""
        url = f"{BASE_URL}{LOGIN_ENDPOINT}"
        payload = {"email": self._email, "password": self._password}

        try:
            async with self._session.post(url, json=payload, timeout=REQUEST_TIMEOUT) as resp:
                if resp.status in (401, 403):
                    raise SolShareAuthError("Invalid email or password")
                if resp.status not in (200, 201):
                    raise SolShareApiError(
                        f"Login failed with HTTP {resp.status}: {await _error_body(resp)}"
                    )
                data = await resp.json()
        except aiohttp.ClientError as err:
            raise SolShareApiError(f"Network error during login: {err}") from err

        self._token = data.get("accessToken")
        if not self._token:
            raise SolShareAuthError(
                f"No accessToken in login response. Keys: {list(data.keys())}"
            )
        _LOGGER.debug("SolShare: authenticated successfully")

    def _headers(self) -> dict:
        if not self._token:
            raise SolShareAuthError("Not authenticated – call authenticate() first")
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }

    async def _get(self, path: str, params: dict | None = None):
        """Make an authenticated GET request, re-authenticating on 401."""
        url = f"{BASE_URL}{path}"
        try:
            async with self._session.get(
                url, headers=self._headers(), params=params, timeout=REQUEST_TIMEOUT
            ) as resp:
                if resp.status == 401:
                    _LOGGER.debug("SolShare: token expired, re-authenticating")
                    await self.authenticate()
                    async with self._session.get(
                        url, headers=self._headers(), params=params, timeout=REQUEST_TIMEOUT
                    ) as resp2:
                        if resp2.status in (401, 403):
                            raise SolShareAuthError(
                                f"Auth still rejected after re-login: HTTP {resp2.status}"
                            )
                        if resp2.status >= 400:
                            raise SolShareApiError(
                                f"HTTP {resp2.status} after re-auth: {await _error_body(resp2)}"
                            )
                        return await resp2.json()
                if resp.status >= 400:
                    raise SolShareApiError(
                        f"HTTP {resp.status}: {await _error_body(resp)}"
                    )
                return await resp.json()
        except aiohttp.ClientError as err:
            raise SolShareApiError(f"Network error: {err}") from err

    async def get_properties(self) -> list[dict]:
        """Return the list of properties for the logged-in consumer."""
        data = await self._get(PROPERTIES_ENDPOINT)
        if isinstance(data, list):
            return data
        return data.get("properties", [])

    async def get_snapshots(
        self,
        property_id: int | str,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[dict]:
        """
        Return hourly energy snapshots for a property.
        from_ts / to_ts are Unix timestamps (integer seconds).
        Defaults to the last 25 hours if not provided.
        """
        now_ts = int(time.time())
        if to_ts is None:
            to_ts = now_ts
        if from_ts is None:
            from_ts = now_ts - (25 * 3600)

        path = SNAPSHOTS_ENDPOINT.format(property_id=property_id)
        params = {
            "type": "hourly",
            "from": from_ts,
            "to": to_ts,
        }
        result = await self._get(path, params=params)
        if isinstance(result, list):
            return result
        return result.get("data", [])

    async def get_allocation(self, property_id: int | str) -> dict:
        """Return the property's monthly solar allocation (fair-share) status."""
        result = await self._get(ALLOCATION_ENDPOINT.format(property_id=property_id))
        return result if isinstance(result, dict) else {}
