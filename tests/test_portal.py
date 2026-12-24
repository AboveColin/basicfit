"""Invoices from the member portal: sign-in, the list and the PDF.

The transactions have the shape the live portal returned on 2026-12-24, with
made-up ids and amounts.
"""

from __future__ import annotations

import copy
from datetime import date

import pytest
from aiohttp import web

from basicfit import (
    BasicFitAPIError,
    BasicFitAuthError,
    BasicFitClient,
    BasicFitNetworkError,
    BasicFitValidationError,
    InvoiceLine,
)

from .conftest import FakeBasicFit, make_jwt

LIST_PATH = "/payments/v2/debt-transactions"

PAYMENT = {
    "date": "14/12/2026",
    "downloadUrl": None,
    "extraInfoKey": None,
    "invoiceId": None,
    "items": [],
    "title": "paid",
    "totalAmount": 29.1,
    "type": "dd",
}
INVOICE_WITH_LINES = {
    "date": "14/12/2026",
    "downloadUrl": "/invoice/get-invoice/10000000002",
    "extraInfoKey": None,
    "invoiceId": 10000000002,
    "items": [
        {"id": "a", "amount": -29.99, "description": "Membership fee", "extraInfoKey": None},
        {"id": "b", "amount": 0.89, "description": "correction", "extraInfoKey": None},
    ],
    "title": "invoice",
    "totalAmount": -29.1,
    "type": "ab,cb",
}
OLD_INVOICE = {
    "date": "16/01/2023",
    "downloadUrl": "/invoice/get-invoice/10000000001",
    "extraInfoKey": None,
    "invoiceId": 10000000001,
    "items": [],
    "title": "Periode: 16-01-2023/12-02-2023",
    "totalAmount": -29.99,
    "type": "ab",
}
CHARGE_WITHOUT_PDF = {
    **OLD_INVOICE,
    "date": "19/12/2022",
    "downloadUrl": None,
    "invoiceId": None,
}


def redirect_to(location: str) -> web.Response:
    return web.Response(status=302, headers={"Location": location})


@pytest.fixture(name="portal")
def fixture_portal(api: FakeBasicFit) -> FakeBasicFit:
    """The fake portal: ``/sso`` starts the session every other path needs."""

    def sign_in(_request: web.Request) -> web.Response:
        response = redirect_to("/overview?app=true")
        response.set_cookie("connect.sid", "session-1")
        return response

    api.handle("/sso", sign_in)
    return api


def serve_transactions(portal: FakeBasicFit, groups: list) -> None:
    def transactions(request: web.Request) -> web.Response:
        if request.cookies.get("connect.sid") != "session-1":
            return web.Response(status=401, text="Unauthorized")
        return web.json_response(groups)

    portal.handle(LIST_PATH, transactions)


async def test_invoices_are_listed_newest_first_without_payments(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    serve_transactions(
        portal, [[OLD_INVOICE, CHARGE_WITHOUT_PDF], [PAYMENT, INVOICE_WITH_LINES]]
    )

    newest, oldest = await client.get_invoices()

    assert newest.invoice_id == "10000000002"
    assert newest.date == date(2026, 12, 14)
    assert newest.amount == 29.1
    assert newest.lines == [
        InvoiceLine("Membership fee", 29.99),
        InvoiceLine("correction", -0.89),
    ]
    assert newest.description == "Membership fee, correction"
    assert oldest.date == date(2023, 1, 16)
    assert oldest.description == "Periode: 16-01-2023/12-02-2023"


async def test_sign_in_and_list_send_what_the_portal_checks(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    serve_transactions(portal, [])

    assert await client.get_invoices() == []

    sign_in, listing = portal.requests
    assert sign_in.query["token"] == client.tokens.access_token
    assert sign_in.query["app"] == "true"
    assert "Chrome/" in sign_in.headers["User-Agent"]
    assert listing.query["debt"] == "true"
    assert listing.headers["mbf-rct-app-api-2-caller"] == "true"


async def test_iso_dates_are_accepted_too(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    serve_transactions(portal, [[{**OLD_INVOICE, "date": "2023-01-16T00:00:00"}]])
    (invoice,) = await client.get_invoices()
    assert invoice.date == date(2023, 1, 16)


async def test_refused_token_is_refreshed_once(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    fresh_token = make_jwt()
    fresh_token = f"{fresh_token}-fresh"
    portal.json("/token", {"access_token": fresh_token, "refresh_token": "refresh-2"})
    serve_transactions(portal, [[OLD_INVOICE]])
    accept_token = portal._routes["/sso"]

    def sign_in(request: web.Request) -> web.StreamResponse:
        if request.query["token"] != fresh_token:
            return redirect_to("https://login.basic-fit.com/?client_id=portal")
        return accept_token(request)

    portal.handle("/sso", sign_in)

    assert len(await client.get_invoices()) == 1
    assert client.tokens.refresh_token == "refresh-2"


async def test_token_refused_after_a_refresh_is_an_auth_error(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    portal.json("/token", {"access_token": make_jwt(), "refresh_token": "refresh-2"})
    portal.handle(
        "/sso", lambda _r: redirect_to("https://login.basic-fit.com/?client_id=portal")
    )
    with pytest.raises(BasicFitAuthError):
        await client.get_invoices()
    assert [r.path for r in portal.requests] == ["/sso", "/token", "/sso"]


@pytest.mark.parametrize("status", [200, 403])
async def test_block_page_at_sign_in_is_an_api_error(
    portal: FakeBasicFit, client: BasicFitClient, status: int
) -> None:
    """A block page is no reason to ask the user to sign in again."""
    portal.text("/sso", "<html>Access Denied</html>", status=status)
    with pytest.raises(BasicFitAPIError) as error:
        await client.get_invoices()
    assert error.value.status_code == status


def _without(key: str) -> list:
    transaction = copy.deepcopy(OLD_INVOICE)
    del transaction[key]
    return [[transaction]]


@pytest.mark.parametrize(
    "payload",
    [
        {"message": "no list"},
        _without("date"),
        _without("totalAmount"),
        [[{**OLD_INVOICE, "date": "yesterday"}]],
    ],
)
async def test_unexpected_list_shape_is_an_api_error(
    portal: FakeBasicFit, client: BasicFitClient, payload: object
) -> None:
    portal.json(LIST_PATH, payload)
    with pytest.raises(BasicFitAPIError, match="unexpected shape"):
        await client.get_invoices()


async def test_html_instead_of_the_list_is_an_api_error(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    portal.text(LIST_PATH, "<html></html>")
    with pytest.raises(BasicFitAPIError, match="unexpected shape"):
        await client.get_invoices()


async def test_failed_list_reports_the_status(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    portal.text(LIST_PATH, "Unauthorized", status=401)
    with pytest.raises(BasicFitAPIError) as error:
        await client.get_invoices()
    assert error.value.status_code == 401


async def test_pdf_is_returned_as_bytes(
    portal: FakeBasicFit, client: BasicFitClient
) -> None:
    pdf = b"%PDF-1.7 invoice"
    portal.handle(
        "/invoice/get-invoice/10000000002",
        lambda _r: web.Response(body=pdf, content_type="application/pdf"),
    )
    assert await client.get_invoice_pdf("10000000002") == pdf


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [("Internal Server Error", 500, "PDF error"), ("<html></html>", 200, "not a PDF")],
)
async def test_failed_pdf_is_an_api_error(
    portal: FakeBasicFit, client: BasicFitClient, body: str, status: int, message: str
) -> None:
    portal.text("/invoice/get-invoice/1", body, status=status)
    with pytest.raises(BasicFitAPIError, match=message):
        await client.get_invoice_pdf("1")


@pytest.mark.parametrize("invoice_id", ["", "../sso", "1?x=2", "²"])
async def test_pdf_id_must_be_digits(
    portal: FakeBasicFit, client: BasicFitClient, invoice_id: str
) -> None:
    with pytest.raises(BasicFitValidationError):
        await client.get_invoice_pdf(invoice_id)
    assert portal.requests == []


async def test_network_error_does_not_show_the_token(
    portal: FakeBasicFit, client: BasicFitClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("basicfit.portal.PORTAL_URL", "http://127.0.0.1:1")
    with pytest.raises(BasicFitNetworkError) as error:
        await client.get_invoices()
    assert client.tokens.access_token not in str(error.value)
    assert error.value.__cause__ is None
