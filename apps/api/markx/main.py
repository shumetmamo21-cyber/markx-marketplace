"""The MarkX API application (blueprint F.2, F.5).

JSON over HTTPS under /api/v1. One error format, a request ID on every
response, and an anti-forgery guard on every request that changes data.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from markx.accounts.router import router as accounts_router
from markx.accounts.schemas import DevSmsOut
from markx.admin.router import router as admin_router
from markx.amharic.router import admin_router as amharic_admin_router
from markx.amharic.router import router as reading_router
from markx.billing.router import admin_router as billing_admin_router
from markx.billing.router import seller_router as billing_seller_router
from markx.catalog.router import admin_router as catalog_admin_router
from markx.catalog.router import router as catalog_router
from markx.core.config import get_config
from markx.core.db import get_engine
from markx.core.errors import ValidationFailed
from markx.core.http import enforce_request_origin, install_error_handlers, install_middleware
from markx.core.logging import configure_logging
from markx.core.phone import InvalidPhoneNumber, normalize_phone
from markx.delivery.router import admin_router as delivery_admin_router
from markx.delivery.router import router as delivery_router
from markx.delivery.router import seller_router as seller_delivery_router
from markx.exports.router import router as exports_router
from markx.help.router import router as help_router
from markx.images.router import admin_router as images_admin_router
from markx.images.router import buyer_router as images_buyer_router
from markx.images.router import media_router as images_media_router
from markx.images.router import public_router as images_public_router
from markx.images.router import seller_router as images_seller_router
from markx.inside.router import router as inside_router
from markx.inside.router import seller_router as inside_seller_router
from markx.leaving.router import router as leaving_router
from markx.notifications.sms import read_dev_sms_inbox
from markx.offers.router import admin_router as offers_admin_router
from markx.offers.router import public_router as offers_public_router
from markx.offers.router import router as offers_router
from markx.ops import refused
from markx.ops.health import readiness
from markx.ops.router import admin_router as ops_admin_router
from markx.ops.router import public_router as ops_public_router
from markx.orders.problem_router import router as problem_router
from markx.orders.problem_router import seller_router as problem_seller_router
from markx.orders.router import admin_router as orders_admin_router
from markx.orders.router import router as orders_router
from markx.orders.router import seller_router as orders_seller_router
from markx.performance.router import router as performance_router
from markx.phones.router import router as phones_router
from markx.posts.router import admin_router as posts_admin_router
from markx.posts.router import photo_router as posts_photo_router
from markx.posts.router import router as posts_router
from markx.questions.router import admin_router as questions_admin_router
from markx.questions.router import buyer_router as questions_buyer_router
from markx.questions.router import public_router as questions_public_router
from markx.questions.router import seller_router as questions_seller_router
from markx.reports.router import admin_router as reports_admin_router
from markx.reports.router import router as reports_router
from markx.reports.router import seller_router as reports_seller_router
from markx.reviews.router import admin_router as reviews_admin_router
from markx.reviews.router import buyer_router as reviews_buyer_router
from markx.reviews.router import public_router as reviews_public_router
from markx.reviews.router import seller_router as reviews_seller_router
from markx.rider.router import admin_router as rider_admin_router
from markx.rider.router import router as rider_router
from markx.rider.router import seller_router as rider_seller_router
from markx.rules.router import admin_router as rules_admin_router
from markx.rules.router import router as rules_router
from markx.rules.router import seller_router as rules_seller_router
from markx.saying_no.router import admin_router as saying_no_admin_router
from markx.saying_no.router import router as saying_no_router
from markx.saying_no.router import seller_router as saying_no_seller_router
from markx.search.router import admin_router as search_admin_router
from markx.search.router import requests_router as product_requests_router
from markx.search.router import router as search_router
from markx.search.router import seller_router as wishes_router
from markx.sellers.router import admin_router as sellers_admin_router
from markx.sellers.router import public_router as sellers_public_router
from markx.sellers.router import router as sellers_router
from markx.teams.router import router as teams_router

API_PREFIX = "/api/v1"


def _health_router() -> APIRouter:
    router = APIRouter(tags=["health"])

    @router.get("/healthz")
    def healthz() -> JSONResponse:
        """Used by uptime monitors. Reports the API and the database."""
        try:
            with get_engine().connect() as connection:
                connection.execute(text("select 1"))
        except Exception:
            return JSONResponse(
                status_code=503, content={"status": "degraded", "api": "up", "database": "down"}
            )
        return JSONResponse(content={"status": "ok", "api": "up", "database": "up"})

    @router.get("/healthz/live")
    def healthz_live() -> JSONResponse:
        """Liveness (D-091): the process answers. Touches nothing outside it,
        so an outage elsewhere never gets a healthy API restarted."""
        return JSONResponse(content={"status": "alive"})

    @router.get("/healthz/ready")
    def healthz_ready() -> JSONResponse:
        """Readiness (D-091): the database answers, its schema is the one this
        release expects, and both file stores answer. 503 until all three
        hold. Words only; details go to the log."""
        result = readiness()
        return JSONResponse(status_code=200 if result.ready else 503, content=result.public())

    return router


def _dev_router() -> APIRouter:
    """Helpers that exist only on a laptop and in tests. Never on a real server."""
    router = APIRouter(prefix="/dev", tags=["dev"])

    @router.get("/sms-inbox", response_model=list[DevSmsOut])
    def sms_inbox(phone: str = Query(min_length=9, max_length=24)) -> list[DevSmsOut]:
        try:
            normalized = normalize_phone(phone)
        except InvalidPhoneNumber as exc:
            raise ValidationFailed("phone_invalid", "Enter an Ethiopian mobile number.") from exc
        return [DevSmsOut(**m) for m in read_dev_sms_inbox(normalized)]

    return router


def create_app() -> FastAPI:
    config = get_config()
    configure_logging(config.log_level)
    for warning in config.startup_warnings():
        logging.getLogger("markx.config").warning(warning)
    app = FastAPI(
        title="MarkX API",
        version="0.1.0",
        docs_url=f"{API_PREFIX}/docs" if not config.is_real_environment else None,
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        dependencies=[Depends(enforce_request_origin)],
    )
    install_middleware(app)
    install_error_handlers(app, refused=refused.note)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(_health_router())
    api.include_router(accounts_router)
    api.include_router(inside_router)
    api.include_router(inside_seller_router)
    api.include_router(phones_router)
    api.include_router(leaving_router)
    api.include_router(teams_router)
    api.include_router(delivery_router)
    api.include_router(delivery_admin_router)
    api.include_router(seller_delivery_router)
    api.include_router(catalog_router)
    api.include_router(catalog_admin_router)
    api.include_router(sellers_public_router)
    api.include_router(sellers_router)
    api.include_router(sellers_admin_router)
    api.include_router(offers_public_router)
    api.include_router(offers_router)
    api.include_router(offers_admin_router)
    api.include_router(orders_router)
    api.include_router(problem_router)
    api.include_router(problem_seller_router)
    api.include_router(orders_seller_router)
    api.include_router(orders_admin_router)
    api.include_router(rider_router)
    api.include_router(rider_seller_router)
    api.include_router(rider_admin_router)
    api.include_router(search_router)
    api.include_router(product_requests_router)
    api.include_router(wishes_router)
    api.include_router(search_admin_router)
    api.include_router(images_public_router)
    api.include_router(images_admin_router)
    api.include_router(images_seller_router)
    api.include_router(images_buyer_router)
    api.include_router(ops_public_router)
    api.include_router(ops_admin_router)
    api.include_router(admin_router)
    api.include_router(reviews_public_router)
    api.include_router(reviews_buyer_router)
    api.include_router(reviews_seller_router)
    api.include_router(reviews_admin_router)
    api.include_router(questions_public_router)
    api.include_router(saying_no_router)
    api.include_router(questions_buyer_router)
    api.include_router(posts_router)
    api.include_router(posts_photo_router)
    api.include_router(questions_seller_router)
    api.include_router(saying_no_seller_router)
    api.include_router(reports_seller_router)
    api.include_router(posts_admin_router)
    api.include_router(questions_admin_router)
    api.include_router(saying_no_admin_router)
    api.include_router(reports_router)
    api.include_router(reports_admin_router)
    api.include_router(exports_router)
    api.include_router(performance_router)
    api.include_router(billing_admin_router)
    api.include_router(billing_seller_router)
    api.include_router(help_router)
    api.include_router(rules_router)
    api.include_router(rules_seller_router)
    api.include_router(rules_admin_router)
    api.include_router(reading_router)
    api.include_router(amharic_admin_router)
    if config.dev_tools_enabled:
        api.include_router(_dev_router())
        api.include_router(images_media_router)
    app.include_router(api)
    return app


app = create_app()
