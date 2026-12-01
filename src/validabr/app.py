"""Aplicacao FastAPI da ValidaBR API com autenticacao por chave, rate limit e landing page."""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Security
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader

from validabr.pix import build_pix_payload
from validabr.schemas import (
    CNPJRequest,
    CNPJResponse,
    CPFRequest,
    CPFResponse,
    EANRequest,
    EANResponse,
    HealthResponse,
    LoteItemResponse,
    LoteRequest,
    LoteResponse,
    PixPayloadRequest,
    PixPayloadResponse,
    UsoResponse,
)
from validabr.storage import (
    AuthError,
    RateLimitError,
    UsageContext,
    authenticate_and_consume,
    authenticate_rapidapi_user,
    check_db_health,
    get_default_db_path,
    init_db,
)
from validabr.validators import (
    validate_cnpj,
    validate_cpf,
    validate_document_auto,
    validate_ean,
)

APP_VERSION = "1.0.0"

_RAPIDAPI_PLAN_MAP: dict[str, str] = {
    "BASIC": "free",
    "FREE": "free",
    "PRO": "pro",
    "ULTRA": "business",
    "MEGA": "business",
    "BUSINESS": "business",
}

_api_key_scheme = APIKeyHeader(
    name="X-API-Key",
    description="Chave de API emitida pela ValidaBR (`vbr_live_...`).",
    auto_error=False,
)


def _declare_api_key_openapi(_api_key: str | None = Security(_api_key_scheme)) -> None:
    """Declara o cabecalho X-API-Key no OpenAPI/Swagger sem duplicar contagem."""
    return None


def _resolve_landing_file() -> Path | None:
    """Localiza landing/index.html relativo a raiz do projeto quando disponivel."""
    candidate = Path(__file__).resolve().parents[2] / "landing" / "index.html"
    return candidate if candidate.is_file() else None


def create_app(
    *,
    db_path: Path | str | None = None,
    rapidapi_proxy_secret: str | None = None,
) -> FastAPI:
    """Fabrica a instancia configuravel da ValidaBR API."""
    resolved_db = Path(db_path) if db_path is not None else get_default_db_path()
    resolved_rapidapi_secret = (
        rapidapi_proxy_secret.strip()
        if rapidapi_proxy_secret is not None
        else os.getenv("VALIDABR_RAPIDAPI_PROXY_SECRET", "").strip()
    )

    init_db(resolved_db)

    application = FastAPI(
        title="ValidaBR API",
        version=APP_VERSION,
        summary="API REST deterministica para validacao de CPF/CNPJ/EAN e geracao de Pix EMV (BACEN).",
        description=(
            "Micro-SaaS 100% deterministico, sem scraping externo, pronto para RapidAPI e Render. "
            "Autenticacao via cabecalho X-API-Key com controle diario de cota em SQLite."
        ),
        openapi_tags=[
            {"name": "Sistema", "description": "Healthcheck, landing comercial e consumo da cota."},
            {"name": "Validacao", "description": "Validacao matematica de CPF, CNPJ, lotes e GTIN/EAN."},
            {"name": "Pix EMV", "description": "Gerador oficial de Pix Copia e Cola estatico (BACEN + CRC16-CCITT)."},
        ],
    )
    application.state.db_path = resolved_db
    application.state.rapidapi_proxy_secret = resolved_rapidapi_secret

    @application.middleware("http")
    async def api_key_and_rate_limit_middleware(request: Request, call_next):
        if not request.url.path.startswith("/v1/"):
            return await call_next(request)

        secret = cast(str, application.state.rapidapi_proxy_secret)
        incoming_secret = request.headers.get("X-RapidAPI-Proxy-Secret", "")
        using_rapidapi = bool(secret) and bool(incoming_secret) and hmac.compare_digest(
            incoming_secret, secret
        )

        try:
            if using_rapidapi:
                rapid_user = request.headers.get("X-RapidAPI-User", "rapidapi-anon")
                rapid_sub = request.headers.get("X-RapidAPI-Subscription", "BASIC").strip().upper()
                plan_code = _RAPIDAPI_PLAN_MAP.get(rapid_sub, "free")
                usage = authenticate_rapidapi_user(
                    application.state.db_path,
                    rapidapi_user=rapid_user,
                    rapidapi_plan=plan_code,
                )
            else:
                raw_key = request.headers.get("X-API-Key")
                usage = authenticate_and_consume(application.state.db_path, raw_key)
        except AuthError as exc:
            return JSONResponse(status_code=401, content={"detail": str(exc)})
        except RateLimitError as exc:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": (
                        f"Cota diaria do plano '{exc.plan}' excedida "
                        f"({exc.limit} requisicoes/dia)."
                    )
                },
                headers={
                    "X-RateLimit-Limit": str(exc.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Plan": exc.plan,
                    "Retry-After": str(exc.retry_after),
                },
            )

        request.state.usage_context = usage
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(usage.limite_diario)
        response.headers["X-RateLimit-Remaining"] = str(usage.restante_hoje)
        response.headers["X-RateLimit-Plan"] = usage.plano
        return response

    @application.get("/", include_in_schema=False)
    def root():
        landing_file = _resolve_landing_file()
        if landing_file is not None:
            return FileResponse(landing_file, media_type="text/html; charset=utf-8")
        return {
            "servico": "ValidaBR API",
            "versao": APP_VERSION,
            "docs": "/docs",
            "health": "/health",
        }

    @application.get("/health", response_model=HealthResponse, tags=["Sistema"])
    def healthcheck() -> HealthResponse:
        return HealthResponse(
            status="ok",
            servico="ValidaBR API",
            versao=APP_VERSION,
            banco_ok=check_db_health(application.state.db_path),
        )

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(_declare_api_key_openapi)])

    @v1.get("/uso", response_model=UsoResponse, tags=["Sistema"])
    def consultar_uso(request: Request) -> UsoResponse:
        usage = cast(UsageContext, request.state.usage_context)
        return UsoResponse(
            cliente=usage.cliente,
            plano=usage.plano,
            limite_diario=usage.limite_diario,
            usado_hoje=usage.usado_hoje,
            restante_hoje=usage.restante_hoje,
        )

    @v1.post("/validar/cpf", response_model=CPFResponse, tags=["Validacao"])
    def endpoint_validar_cpf(body: CPFRequest) -> CPFResponse:
        return CPFResponse(**validate_cpf(body.cpf))

    @v1.post("/validar/cnpj", response_model=CNPJResponse, tags=["Validacao"])
    def endpoint_validar_cnpj(body: CNPJRequest) -> CNPJResponse:
        return CNPJResponse(**validate_cnpj(body.cnpj))

    @v1.post("/validar/lote", response_model=LoteResponse, tags=["Validacao"])
    def endpoint_validar_lote(body: LoteRequest) -> LoteResponse:
        items = [LoteItemResponse(**validate_document_auto(doc)) for doc in body.documentos]
        valid_count = sum(1 for item in items if item.valido)
        return LoteResponse(
            total=len(items),
            total_validos=valid_count,
            total_invalidos=len(items) - valid_count,
            resultados=items,
        )

    @v1.post("/pix/payload", response_model=PixPayloadResponse, tags=["Pix EMV"])
    def endpoint_pix_payload(body: PixPayloadRequest) -> PixPayloadResponse:
        try:
            result = build_pix_payload(
                chave=body.chave,
                nome_recebedor=body.nome_recebedor,
                cidade=body.cidade,
                valor=body.valor,
                txid=body.txid,
                descricao=body.descricao,
                tipo_chave=body.tipo_chave,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return PixPayloadResponse(**result)

    @v1.post("/validar/ean", response_model=EANResponse, tags=["Validacao"])
    def endpoint_validar_ean(body: EANRequest) -> EANResponse:
        return EANResponse(**validate_ean(body.codigo, formato=body.formato))

    application.include_router(v1)
    return application


app = create_app()
