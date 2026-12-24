"""
Invoices from the Basic-Fit member portal, ``my.basic-fit.com``.

The app has no invoice endpoint of its own. It opens the portal in a web view
and signs in there with its access token, and this module does the same. The
portal answers only clients that look like a browser: it checks both the
``User-Agent`` and the TLS handshake. aiohttp cannot change its handshake, so
these requests go through ``curl_cffi``.

A portal session is opened for each call and dropped afterwards. That costs one
extra request, and there is no second login that can expire.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from curl_cffi import AsyncSession, Response
from curl_cffi.requests.exceptions import RequestException

from .auth import AuthManager
from .constants import DEFAULT_TIMEOUT, PORTAL_API_HEADERS, PORTAL_URL
from .exceptions import (
    BasicFitAPIError,
    BasicFitAuthError,
    BasicFitNetworkError,
    BasicFitValidationError,
)
from .models import Invoice


class BasicFitPortalClient:
    """Reads invoices from the member portal with the app's access token."""

    def __init__(self, auth: AuthManager) -> None:
        self._auth = auth

    async def get_invoices(self) -> list[Invoice]:
        """Return every invoice that has a PDF, most recent first."""
        async with self._signed_in_session() as session:
            response = await _get(
                session, "/payments/v2/debt-transactions", {"debt": "true"}
            )
        if response.status_code != 200:
            raise BasicFitAPIError("invoice list error", response.status_code)
        try:
            transactions = _flatten(json.loads(response.content))
            invoices = [
                Invoice.from_api(transaction)
                for transaction in transactions
                if transaction.get("downloadUrl")
            ]
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            raise BasicFitAPIError(
                f"invoice list has an unexpected shape: {err!r}", response.status_code
            ) from err
        invoices.sort(key=lambda invoice: invoice.date, reverse=True)
        return invoices

    async def get_invoice_pdf(self, invoice_id: str) -> bytes:
        """Return the PDF of one invoice."""
        if not (invoice_id.isascii() and invoice_id.isdigit()):
            raise BasicFitValidationError("invoice_id must contain only digits")
        async with self._signed_in_session() as session:
            response = await _get(session, f"/invoice/get-invoice/{invoice_id}")
        if response.status_code != 200:
            raise BasicFitAPIError("invoice PDF error", response.status_code)
        if not response.content.startswith(b"%PDF-"):
            raise BasicFitAPIError("invoice is not a PDF", response.status_code)
        return response.content

    @asynccontextmanager
    async def _signed_in_session(self) -> AsyncIterator[AsyncSession]:
        """Yield a session with a portal login, refreshing the token once."""
        async with AsyncSession(
            impersonate="chrome", timeout=DEFAULT_TIMEOUT, allow_redirects=False
        ) as session:
            token = await self._auth.async_get_access_token()
            if not await _sign_in(session, token):
                token = await self._auth.async_get_access_token(force_refresh=True)
                if not await _sign_in(session, token):
                    raise BasicFitAuthError("the member portal refused the access token")
            yield session


async def _sign_in(session: AsyncSession, access_token: str) -> bool:
    """Sign in to the portal; False means it does not accept this token."""
    response = await _get(session, "/sso", {"token": access_token, "app": "true"})
    if response.status_code != 302:
        raise BasicFitAPIError("member portal sign-in error", response.status_code)
    # A good token redirects within the portal, a bad one to the login website.
    redirect_host = urlsplit(response.headers.get("location") or "").netloc
    return redirect_host in ("", urlsplit(PORTAL_URL).netloc)


async def _get(
    session: AsyncSession, path: str, params: dict[str, str] | None = None
) -> Response:
    try:
        return await session.get(
            f"{PORTAL_URL}{path}", params=params, headers=PORTAL_API_HEADERS
        )
    except RequestException as err:
        # The sign-in URL holds the access token, so the error text stays out.
        raise BasicFitNetworkError(
            f"request to {path} failed: {type(err).__name__}"
        ) from None


def _flatten(groups: list[Any]) -> list[dict[str, Any]]:
    """Return the transactions; the portal groups an invoice with its payment."""
    return [transaction for group in groups for transaction in group]
