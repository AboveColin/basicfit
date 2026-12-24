"""Shared fixtures for the Basic-Fit client tests.

The library talks to three fixed hosts held in module constants, so the tests
redirect those constants at one loopback server rather than mocking aiohttp.
Mocking libraries for aiohttp lag its releases and break the suite on an
unrelated bump; a real server does not.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from aiohttp import ClientSession, web

from basicfit import AuthManager, BasicFitClient, BasicFitContentClient, TokenSet

#: A real Contentful club response, written by scripts/record_contentful_clubs.py.
RECORDED_CLUBS_PATH = Path(__file__).parent / "fixtures" / "contentful_clubs.json"


def recorded_clubs_response() -> dict[str, Any]:
    """Return the recorded ``SEARCH_CLUB_QUERY`` response, freshly parsed."""
    return json.loads(RECORDED_CLUBS_PATH.read_text(encoding="utf-8"))


def recorded_club_items() -> list[dict[str, Any]]:
    """Return the recorded club items: Kadoelen (NL), Brussels (BE), Arnhem (closed)."""
    return recorded_clubs_response()["data"]["clubCollection"]["items"]


def make_jwt(exp: int | None = None) -> str:
    """Build a JWT whose only meaningful claim is ``exp``.

    Nothing verifies the signature; the library only base64-decodes the middle
    segment to learn when the access token stops being usable.
    """
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    claims = {"exp": exp if exp is not None else int(time.time()) + 3600}
    body = (
        base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    )
    return f"{header}.{body}.signature"


class FakeBasicFit:
    """A loopback server standing in for the token, data and Contentful hosts.

    ``requests`` records every request, and ``bodies`` the decoded JSON of each
    POST, so a test can assert on what the client actually sent.
    """

    def __init__(self) -> None:
        self.app = web.Application()
        self.requests: list[web.Request] = []
        self.bodies: list[dict] = []
        self._routes: dict[str, Callable[[web.Request], web.StreamResponse]] = {}
        self.app.router.add_route("*", "/{tail:.*}", self._dispatch)
        self.url = ""

    def handle(self, path: str, handler: Callable[[web.Request], web.StreamResponse]) -> None:
        """Answer ``path`` with ``handler``."""
        self._routes[path] = handler

    def json(self, path: str, payload: object, status: int = 200) -> None:
        """Answer ``path`` with a JSON body."""
        self.handle(path, lambda _r: web.json_response(payload, status=status))

    def text(self, path: str, body: str, status: int = 200) -> None:
        """Answer ``path`` with a plain body, whatever it contains."""
        self.handle(path, lambda _r: web.Response(text=body, status=status))

    def sequence(self, path: str, *responses: object) -> None:
        """Answer ``path`` with each response in turn, repeating the last."""
        remaining = list(responses)

        def handler(_request: web.Request) -> web.StreamResponse:
            item = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            status, payload = item if isinstance(item, tuple) else (200, item)
            return web.json_response(payload, status=status)

        self.handle(path, handler)

    async def _dispatch(self, request: web.Request) -> web.StreamResponse:
        self.requests.append(request)
        if request.method == "POST":
            try:
                self.bodies.append(await request.json())
            except Exception:  # noqa: BLE001  a non-JSON body is a valid case
                self.bodies.append({})
        handler = self._routes.get(request.path)
        if handler is None:
            return web.Response(status=404, text="{}")
        result = handler(request)
        return await result if hasattr(result, "__await__") else result


@pytest_asyncio.fixture
async def api(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FakeBasicFit]:
    """A running fake, with every hard-coded host pointed at it."""
    fake = FakeBasicFit()
    runner = web.AppRunner(fake.app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    fake.url = f"http://127.0.0.1:{runner.addresses[0][1]}"

    monkeypatch.setattr("basicfit.auth.AUTH_URL", fake.url)
    monkeypatch.setattr("basicfit.client.API_BASE", f"{fake.url}/api")
    monkeypatch.setattr("basicfit.content.CONTENTFUL_URL", f"{fake.url}/graphql")
    monkeypatch.setattr("basicfit.portal.PORTAL_URL", fake.url)
    try:
        yield fake
    finally:
        await runner.cleanup()


@pytest_asyncio.fixture
async def session() -> AsyncIterator[ClientSession]:
    """A session the test owns, so client.close() must leave it open."""
    async with ClientSession() as open_session:
        yield open_session


@pytest.fixture(name="tokens")
def fixture_tokens() -> TokenSet:
    """A token set whose access token is still valid for an hour."""
    return TokenSet(refresh_token="refresh-1", access_token=make_jwt(), access_expires_at=int(time.time()) + 3600)


@pytest_asyncio.fixture
async def client(
    api: FakeBasicFit, session: ClientSession, tokens: TokenSet
) -> AsyncIterator[BasicFitClient]:
    """A client with a valid access token, so no refresh happens by accident."""
    auth = AuthManager(session, tokens)
    instance = BasicFitClient(auth, session)
    yield instance
    await instance.close()


@pytest_asyncio.fixture
async def content_client(
    api: FakeBasicFit, session: ClientSession
) -> AsyncIterator[BasicFitContentClient]:
    """A content client on a session the test owns, pointed at the fake."""
    instance = BasicFitContentClient(session)
    yield instance
    await instance.close()


@pytest.fixture(autouse=True)
def no_outbound_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that tries to resolve a name outside loopback.

    This is a tripwire, not a limit: every test here talks to a fake on
    127.0.0.1, so correct tests never notice it exists. It is here because a
    test that points a client at a real host looks exactly like a test that
    points it at a fake, right up until the suite is talking to production.

    The guard sits on getaddrinfo rather than on connect, because that is where
    every outbound connection starts and it is the last point at which the
    hostname is still readable. Guarding the socket instead reports an empty
    address list, which says nothing about what went wrong.
    """
    import socket

    allowed = {"127.0.0.1", "::1", "localhost", ""}
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if host is not None and str(host) not in allowed:
            raise AssertionError(
                f"a test tried to reach {host!r}. Tests must only talk to the "
                "local fake: point the client at the api fixture, not a real "
                "host."
            )
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
