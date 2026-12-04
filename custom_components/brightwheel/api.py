"""Async API client for Brightwheel.

Modified 2026 by sNNNeaker: email/2FA login, new entities.
Enhanced fork: cookie/CSRF rotation persistence, real error logging,
Cloudflare/rate-limit separation, and browser cookie validation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date
import json
import logging
import re
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

API_HOST = "https://schools.mybrightwheel.com"
BASE_URL = f"{API_HOST}/api/v1"
COOKIE_NAME = "_brightwheel_v2"
TIMEOUT = 15

_BASE_HEADERS = {
    "X-Client-Name": "web",
    "X-Client-Version": "225",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
    ),
    "Origin": "https://schools.mybrightwheel.com",
    "Referer": "https://schools.mybrightwheel.com/",
}


class BrightwheelError(Exception):
    """Base error for Brightwheel."""


class BrightwheelAuthError(BrightwheelError):
    """Authentication failed or expired."""


class BrightwheelForbiddenError(BrightwheelError):
    """Authenticated user lacks permission for this specific resource (e.g. Approved Pickup)."""


class BrightwheelConnectionError(BrightwheelError):
    """Brightwheel could not be reached or temporarily blocked the request."""


def _safe_excerpt(text: str, limit: int = 240) -> str:
    """Return a compact, single-line excerpt for logs without leaking tokens."""
    compact = re.sub(r"\s+", " ", text or "").strip()
    if len(compact) > limit:
        compact = compact[:limit] + "..."
    return compact


def _looks_like_bot_block(status: int, text: str, content_type: str) -> bool:
    """Detect Cloudflare/WAF HTML challenges so they don't falsely expire auth."""
    if status not in (403, 429, 503):
        return False
    lower = (text or "").lower()
    if "text/html" in (content_type or "").lower():
        return True
    return any(
        marker in lower
        for marker in ("just a moment", "cf-browser-verification", "cloudflare", "<html")
    )


def normalize_cookie_value(raw: str) -> str:
    """Accept either a raw _brightwheel_v2 value or a full Cookie header string."""
    cleaned = raw.strip()
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    if f"{COOKIE_NAME}=" in cleaned:
        for part in cleaned.split(";"):
            part = part.strip()
            if part.startswith(f"{COOKIE_NAME}="):
                return part.split("=", 1)[1].strip()
    return cleaned


class BrightwheelApi:
    """Client for the (unofficial) Brightwheel web API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token: str | None = None,
        cookie: str | None = None,
        csrf: str | None = None,
        guardian_id: str | None = None,
        on_credentials_updated: Callable[[dict[str, str | None]], None] | None = None,
    ) -> None:
        """Initialize with the shared HA session and optional credentials."""
        self._session = session
        self._token = token
        self._cookie = cookie
        self._csrf = csrf
        self._guardian_id = guardian_id
        self._on_credentials_updated = on_credentials_updated

    def _headers(self, authenticated: bool) -> dict[str, str]:
        headers = dict(_BASE_HEADERS)
        if authenticated:
            if self._token:
                headers["X-Parse-Session-Token"] = self._token
            if self._cookie:
                headers["Cookie"] = f"{COOKIE_NAME}={self._cookie}"
            if self._csrf:
                headers["X-CSRF-Token"] = self._csrf
        return headers

    def _persist_if_rotated(
        self,
        new_cookie: str | None,
        new_csrf: str | None,
        new_token: str | None = None,
    ) -> None:
        """Update in-memory credentials and notify HA when Brightwheel rotates them."""
        changed = False
        if new_cookie and new_cookie != self._cookie:
            self._cookie = new_cookie
            changed = True
        if new_csrf and new_csrf != self._csrf:
            self._csrf = new_csrf
            changed = True
        if new_token and new_token != self._token:
            self._token = new_token
            changed = True
        if changed:
            _LOGGER.debug("Brightwheel rotated session credentials; persisting update")
            if self._on_credentials_updated is not None:
                self._on_credentials_updated(
                    {
                        "token": self._token,
                        "cookie": self._cookie,
                        "csrf": self._csrf,
                        "guardian_id": self._guardian_id,
                    }
                )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        authenticated: bool = True,
        login: bool = False,
    ) -> tuple[dict[str, Any], str | None]:
        """Send a request, return (json body, cookie value if set)."""
        url = f"{API_HOST}{path}" if path.startswith("/api/") else f"{BASE_URL}{path}"
        try:
            async with asyncio.timeout(TIMEOUT):
                async with self._session.request(
                    method,
                    url,
                    json=payload,
                    params=params,
                    headers=self._headers(authenticated),
                ) as resp:
                    status = resp.status
                    content_type = resp.headers.get("Content-Type", "")
                    text = await resp.text()
                    morsel = resp.cookies.get(COOKIE_NAME)
                    cookie = morsel.value if morsel else None
                    resp_csrf = resp.headers.get("X-CSRF-Token")
        except TimeoutError as err:
            _LOGGER.warning("Timeout calling Brightwheel %s %s", method, path)
            raise BrightwheelConnectionError("Timeout talking to Brightwheel") from err
        except aiohttp.ClientError as err:
            _LOGGER.warning("Connection error calling Brightwheel %s %s: %s", method, path, err)
            raise BrightwheelConnectionError("Cannot reach Brightwheel") from err

        if _looks_like_bot_block(status, text, content_type):
            _LOGGER.warning(
                "Brightwheel %s %s blocked by WAF/rate-limit (HTTP %s, %s)",
                method,
                path,
                status,
                content_type,
            )
            raise BrightwheelConnectionError(
                f"Brightwheel temporarily blocked request (HTTP {status})"
            )

        if status == 403 and (
            "E2094" in text
            or "E1203" in text
            or "not permitted" in text.lower()
            or "not authorized to access this resource" in text.lower()
        ):
            _LOGGER.debug(
                "Brightwheel resource forbidden on %s %s (HTTP 403): %s",
                method,
                path,
                _safe_excerpt(text),
            )
            raise BrightwheelForbiddenError(
                f"Not permitted to access {path}"
            )
        if status in (401, 403) or "E1200" in text:
            _LOGGER.warning(
                "Brightwheel auth rejected on %s %s (HTTP %s): %s",
                method,
                path,
                status,
                _safe_excerpt(text),
            )
            raise BrightwheelAuthError("Authentication rejected")
        if login and status in (400, 422):
            _LOGGER.warning(
                "Brightwheel login rejected on %s %s (HTTP %s): %s",
                method,
                path,
                status,
                _safe_excerpt(text),
            )
            raise BrightwheelAuthError("Login rejected")
        if status == 429 or status >= 500:
            _LOGGER.warning(
                "Brightwheel unavailable on %s %s (HTTP %s): %s",
                method,
                path,
                status,
                _safe_excerpt(text),
            )
            raise BrightwheelConnectionError(f"Brightwheel unavailable (HTTP {status})")
        if status >= 400:
            _LOGGER.warning(
                "Brightwheel unexpected error on %s %s (HTTP %s): %s",
                method,
                path,
                status,
                _safe_excerpt(text),
            )
            raise BrightwheelError(f"Unexpected HTTP status {status}")

        data: dict[str, Any] = {}
        if text:
            try:
                parsed = json.loads(text)
            except ValueError as err:
                _LOGGER.warning(
                    "Invalid JSON from Brightwheel %s %s: %s",
                    method,
                    path,
                    _safe_excerpt(text),
                )
                raise BrightwheelError("Invalid JSON from Brightwheel") from err
            if isinstance(parsed, dict):
                data = parsed

        if authenticated:
            self._persist_if_rotated(
                new_cookie=cookie,
                new_csrf=resp_csrf or (data.get("csrf") if isinstance(data.get("csrf"), str) else None),
                new_token=data.get("token") if isinstance(data.get("token"), str) else None,
            )

        return data, cookie

    async def async_start_login(self, email: str, password: str) -> bool:
        """Start login; return True if a 2FA code was emailed."""
        data, cookie = await self._request(
            "POST",
            "/sessions/start",
            payload={"user": {"email": email, "password": password}},
            authenticated=False,
            login=True,
        )
        if cookie:
            self._cookie = cookie
        return data.get("2fa_required") is True

    async def async_finish_login(
        self, email: str, password: str, code: str | None
    ) -> dict[str, str | None]:
        """Finish login and return token, cookie, csrf and guardian_id."""
        payload: dict[str, Any] = {"user": {"email": email, "password": password}}
        if code:
            payload["2fa_code"] = code
        data, cookie = await self._request(
            "POST", "/sessions", payload=payload, authenticated=False, login=True
        )
        user = data.get("user")
        guardian_id = user.get("object_id") if isinstance(user, dict) else None
        self._token = data.get("token") or None
        self._cookie = cookie or self._cookie
        self._csrf = data.get("csrf") or None
        if not (self._token or self._cookie):
            raise BrightwheelAuthError("Login returned no credentials")
        self._guardian_id = guardian_id
        return {
            "token": self._token,
            "cookie": self._cookie,
            "csrf": self._csrf,
            "guardian_id": guardian_id,
        }

    async def async_validate_cookie(
        self,
        cookie: str,
        csrf: str | None = None,
        token: str | None = None,
    ) -> dict[str, str | None]:
        """Validate a browser _brightwheel_v2 cookie and return credentials + email."""
        self._cookie = normalize_cookie_value(cookie)
        self._csrf = csrf.strip() if csrf and csrf.strip() else None
        self._token = token.strip() if token and token.strip() else None
        if not self._cookie and not self._token:
            raise BrightwheelAuthError("No cookie or session token provided")

        data, new_cookie = await self._request("GET", "/users/me")
        if new_cookie:
            self._cookie = new_cookie
        guardian_id = data.get("object_id")
        if not guardian_id:
            raise BrightwheelAuthError("Session cookie did not return a valid user")
        self._guardian_id = str(guardian_id)
        return {
            "email": (data.get("email") or "").strip() or None,
            "token": self._token,
            "cookie": self._cookie,
            "csrf": self._csrf,
            "guardian_id": self._guardian_id,
        }

    async def async_get_guardian_id(self) -> str:
        """Return the guardian id of the logged-in user."""
        guardian_id = None
        try:
            data, _ = await self._request("GET", "/users/me")
            guardian_id = data.get("object_id")
        except BrightwheelAuthError:
            raise
        except BrightwheelError:
            guardian_id = None
        guardian_id = guardian_id or self._guardian_id
        if not guardian_id:
            raise BrightwheelError("Guardian id unknown")
        self._guardian_id = guardian_id
        return guardian_id

    async def async_get_students(self) -> list[dict[str, Any]]:
        """Return the student dicts of this guardian."""
        guardian_id = await self.async_get_guardian_id()
        data, _ = await self._request("GET", f"/guardians/{guardian_id}/students")
        students: list[dict[str, Any]] = []
        for item in data.get("students") or []:
            if not isinstance(item, dict):
                continue
            student = item.get("student", item)
            if isinstance(student, dict) and student.get("object_id"):
                students.append(student)
        return students

    async def async_get_school_names(self) -> dict[str, str]:
        """Return {school_id: name} from the guardian's school invites (/users/me)."""
        try:
            data, _ = await self._request("GET", "/users/me")
        except BrightwheelError:
            return {}
        names: dict[str, str] = {}
        for invite in data.get("school_invites") or []:
            school = invite.get("school") if isinstance(invite, dict) else None
            if not isinstance(school, dict):
                continue
            school_id, name = school.get("object_id"), school.get("name")
            if school_id and isinstance(name, str) and name.strip():
                names[str(school_id)] = name.strip()
            else:
                _LOGGER.debug("School invite without a name, keys: %s", sorted(school))
        return names

    async def async_get_school_name(self, school_id: str) -> str | None:
        """Return the school's name, or None if Brightwheel doesn't tell us.

        Best effort: the endpoint is not confirmed, so any error (even 401/403)
        just means "unknown" and must not trigger a reauth.
        """
        try:
            data, _ = await self._request("GET", f"/schools/{school_id}")
        except BrightwheelError:
            return None
        school = data.get("school") if isinstance(data.get("school"), dict) else data
        name = school.get("name")
        return (name.strip() or None) if isinstance(name, str) else None

    async def async_get_activities(
        self, student_id: str, start: date, end_exclusive: date
    ) -> list[dict[str, Any]]:
        """Return activities from start up to (excluding) end_exclusive."""
        data, _ = await self._request(
            "GET",
            f"/students/{student_id}/activities",
            params={
                "page": 0,
                "page_size": 100,
                "start_date": start.isoformat(),
                "end_date": end_exclusive.isoformat(),
            },
        )
        return [a for a in data.get("activities") or [] if isinstance(a, dict)]

    async def async_get_message_threads(
        self, page_limit: int = 25
    ) -> list[dict[str, Any]]:
        """Return recent message threads via /api/v2 (best effort)."""
        guardian_id = await self.async_get_guardian_id()
        try:
            data, _ = await self._request(
                "GET",
                f"/api/v2/guardians/{guardian_id}/message_threads",
                params={"page_limit": page_limit},
            )
        except BrightwheelAuthError:
            raise
        except BrightwheelError:
            return []
        return [t for t in data.get("results") or [] if isinstance(t, dict)]

    async def async_get_submission_summaries(
        self, student_id: str, page_size: int = 25
    ) -> list[dict[str, Any]]:
        """Return student forms/documents via /api/v2 (best effort)."""
        try:
            data, _ = await self._request(
                "GET",
                f"/api/v2/students/{student_id}/submission_summaries",
                params={"page_size": page_size},
            )
        except BrightwheelAuthError:
            raise
        except BrightwheelError:
            return []
        return [
            f
            for f in data.get("enrollment_form_submission_summaries") or []
            if isinstance(f, dict)
        ]

    async def async_get_signup_sheets(
        self, page_size: int = 25
    ) -> list[dict[str, Any]]:
        """Return parent sign-up sheets via /api/v2 (best effort)."""
        try:
            data, _ = await self._request(
                "GET",
                "/api/v2/sign_up/sheets/parent_summary",
                params={"page_size": page_size},
            )
        except BrightwheelAuthError:
            raise
        except BrightwheelError:
            return []
        return [s for s in data.get("results") or [] if isinstance(s, dict)]
