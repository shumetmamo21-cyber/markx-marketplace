"""The routes of a page that is open inside Telegram (D-202)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile

from markx.accounts import telegram_link
from markx.accounts.deps import (
    CurrentPrincipal,
    OptionalPrincipal,
    SellerContext,
    require_seller,
)
from markx.accounts.models import SessionKind, SignInMethod, User
from markx.accounts.router import (
    _browser_token_or_new,
    _clear_session_cookies,
    _me,
    _set_browser_cookie,
    _set_session_cookies,
)
from markx.accounts.schemas import EmailSignInIn, SessionOut
from markx.core import cookies
from markx.core.config import get_config
from markx.core.errors import Conflict
from markx.core.http import Db, client_ip
from markx.core.schemas import Ok
from markx.core.turns.queue import InTurn
from markx.inside import links, service, to_chat
from markx.inside.schemas import (
    SendPriceListIn,
    TelegramAppCreateIn,
    TelegramAppOpenIn,
    TelegramAppOut,
    TelegramAppPhoneOut,
)
from markx.offers import digital, price_list
from markx.orders import number
from markx.sellers import selectors
from markx.telegram_bot import price_list as bot_list

router = APIRouter(prefix="/telegram-app", tags=["telegram"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: offers"])


def _visit(request: Request) -> str | None:
    return cookies.read(request, "tg_app")


def _signed_in(response: Response, db: Db, token: str, browser: str) -> None:
    _set_session_cookies(response, token, SessionKind.CUSTOMER)
    _set_browser_cookie(response, db, browser)


@router.post("/open", response_model=TelegramAppOut)
def open_inside_telegram(
    body: TelegramAppOpenIn, request: Request, response: Response, db: Db
) -> TelegramAppOut:
    """The page was opened inside Telegram: its signed start-up data, which is good once and for
    minutes. Whoever has connected this Telegram account is signed in; for anybody else nothing is
    made (F-35). Whoever was signed in here from another Telegram account is so no more."""
    browser = _browser_token_or_new(request)
    session = cookies.read(request, "session")
    opened = service.open_app(
        db, init_data=body.init_data, ip=client_ip(request),
        user_agent=request.headers.get("user-agent"), session_token=session,
        visit_token=_visit(request), browser_token=browser,
    )  # fmt: skip
    if opened.visit_token is not None:
        cookies.put(response, "tg_app", opened.visit_token, max_age=service.VISIT_HOURS * 60 * 60)
    if opened.other_person:
        cookies.drop(response, "cart")
    if opened.session_token is not None:
        _signed_in(response, db, opened.session_token, browser)
    elif opened.ended:
        _clear_session_cookies(response)
    return TelegramAppOut(
        standing=opened.standing, signed_in=opened.session_token is not None, fresh=True,
        changed=opened.session_token is not None or opened.ended,
    )  # fmt: skip


@router.get("", response_model=TelegramAppOut)
def read_inside_telegram(request: Request, principal: OptionalPrincipal, db: Db) -> TelegramAppOut:
    """Whether this page is open inside Telegram, what MarkX knows of that Telegram account, and whose
    links open it there."""
    found = service.known(db, _visit(request), principal.user if principal else None)
    return TelegramAppOut(
        standing=found.standing, first_name=found.first_name, fresh=found.fresh,
        signed_in=principal is not None, ask_to_write=found.ask_to_write,
        ask_for_shop=found.ask_for_shop, bot=links.bot_of(db),
        chat=telegram_link.bot_username() if telegram_link.linking_available() else None,
    )  # fmt: skip


def _session_out(
    request: Request, response: Response, db: Db, signed_in: tuple[User, str], browser: str,
    *, is_new: bool = False,
) -> SessionOut:  # fmt: skip
    user, token = signed_in
    _signed_in(response, db, token, browser)
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.MINI_APP),
        is_new_account=is_new,
    )


@router.post("/enter", response_model=SessionOut)
def enter_inside_telegram(request: Request, response: Response, db: Db) -> SessionOut:
    """ "Sign in", for whoever has an account with this Telegram account: after signing out, or after
    "Disconnect Telegram", which connects it again. 409 `telegram_app_open_again` when the page has
    been open for longer than a sign-in counts as recent."""
    browser = _browser_token_or_new(request)
    done = service.enter(
        db, visit_token=_visit(request), ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        session_token=cookies.read(request, "session"), browser_token=browser,
    )  # fmt: skip
    return _session_out(request, response, db, done, browser)


@router.post("/create", response_model=SessionOut, status_code=201)
def create_inside_telegram(
    body: TelegramAppCreateIn, request: Request, response: Response, db: Db
) -> SessionOut:
    """F-35: "Go on with this Telegram account", a new account. Refused while an account has it."""
    browser = _browser_token_or_new(request)
    done = service.create(
        db, visit_token=_visit(request), language=body.language, rules_seen=body.rules_seen,
        ip=client_ip(request), user_agent=request.headers.get("user-agent"),
        session_token=cookies.read(request, "session"), browser_token=browser,
    )  # fmt: skip
    return _session_out(request, response, db, done, browser, is_new=True)


@router.post("/sign-in-email", response_model=SessionOut, dependencies=[InTurn])
def sign_in_with_email_inside_telegram(
    body: EmailSignInIn, request: Request, response: Response, db: Db
) -> SessionOut:
    """F-35: "I have an account with an email address": the usual sign-in, with every limit of it
    (D-119). It connects nothing: that the account page does, with a code from the bot (D-130)."""
    browser = _browser_token_or_new(request)
    user, token = service.sign_in_with_email(
        db, visit_token=_visit(request), email=body.email, password=body.password,
        ip=client_ip(request), user_agent=request.headers.get("user-agent"),
        session_token=cookies.read(request, "session"), browser_token=browser,
    )  # fmt: skip
    _signed_in(response, db, token, browser)
    return SessionOut(
        me=_me(db, user, SessionKind.CUSTOMER, token, None, SignInMethod.PASSWORD),
        is_new_account=False,
    )


@router.post("/phone/ask", response_model=Ok)
def ask_telegram_for_the_phone(request: Request, db: Db) -> Ok:
    """The page is about to have Telegram ask for the number. Telegram sends it to MarkX's bot."""
    service.ask_for_phone(db, _visit(request))
    return Ok()


@router.post("/phone", response_model=TelegramAppPhoneOut)
def take_the_phone_from_telegram(
    request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> TelegramAppPhoneOut:
    """The number, once Telegram has sent it; then MarkX keeps it no longer. `none`: nothing is
    waited for, or it was no Ethiopian mobile number."""
    took = service.take_phone(
        db, _visit(request), principal.user if principal is not None else None
    )
    if took.phone is not None:
        # An order with it has a confirmed number (D-208).
        browser = _browser_token_or_new(request)
        number.confirmed_inside(db, browser, took.phone)
        _set_browser_cookie(response, db, browser)
    return TelegramAppPhoneOut.model_validate(
        {"state": took.state, "phone": took.phone, "of_another": took.of_another}
    )


@router.post("/may-write", response_model=Ok)
def telegram_may_write(request: Request, principal: OptionalPrincipal, db: Db) -> Ok:
    """The person let the bot write to them, in Telegram's own question."""
    service.said_yes(db, _visit(request), principal.user if principal is not None else None)
    return Ok()


_SLUG = "^[a-z0-9]+(-[a-z0-9]+)*$"


def _link_of(db: Db, bot: str, kind: str, slug: str, lang: str) -> str | None:
    """What opens inside Telegram; on the site, where nobody could buy any of it there (D-207)."""
    product = kind == "product"
    shop = None if product else selectors.public_store(db, slug)
    if digital.nothing_else(
        db, seller_id=shop[0].id if shop else None, product_slug=slug if product else None
    ) and (product or shop):
        origin = get_config().public_origin.rstrip("/")
        return f"{origin}/{lang}/{'p' if product else 's'}/{slug}"
    return (links.product_link if product else links.shop_link)(bot, lang, slug)


@router.post("/send-file", response_model=Ok)
def send_file_to_my_chat(
    principal: CurrentPrincipal,
    db: Db,
    file: Annotated[UploadFile, File()],
    as_photo: Annotated[bool, Form()] = False,
    kind: Annotated[str | None, Form(pattern="^(product|store)$")] = None,
    slug: Annotated[str | None, Form(pattern=_SLUG, max_length=200)] = None,
    lang: Annotated[str, Form(pattern="^(am|en)$")] = "am",
) -> Ok:
    """A file that a page of MarkX made (a sign, a card), into the person's own chat with the bot: a
    page inside Telegram cannot save one on every phone. `kind` and `slug`: the shop or the product
    it is about, whose link then stands under it."""
    bot = links.bot_of(db)
    about = None
    if bot and kind and slug:
        about = _link_of(db, bot, kind, slug, lang)
    data = file.file.read(to_chat.MOST_BYTES + 1)
    to_chat.send_file(
        principal.user, name=file.filename or "file", media_type=file.content_type or "",
        data=data, caption=about, as_photo=as_photo,
    )  # fmt: skip
    return Ok()


@seller_router.post("/price-list/send", response_model=Ok)
def send_price_list_to_my_chat(
    context: Annotated[SellerContext, Depends(require_seller())], body: SendPriceListIn, db: Db
) -> Ok:
    """The shop's price list as a message of the bot in the chat of whoever asks, with a link on each
    product, ready to be forwarded to the shop's channel (D-202). For a page inside Telegram, where
    neither sharing nor copying works on every phone."""
    made = price_list.for_telegram(
        db, context.seller, body.list_lang, category=body.category, bot=links.bot_of(db)
    )
    if made.text is None:
        raise Conflict("price_list_empty", made.why_words or "There is no list now.")
    to_chat.send_message(context.principal.user, {"text": made.text, **bot_list.as_message(made)})
    return Ok()
