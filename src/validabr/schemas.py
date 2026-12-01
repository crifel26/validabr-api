"""Esquemas Pydantic v2 de entrada e saida da ValidaBR API."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"]
    servico: str
    versao: str
    banco_ok: bool


class CPFRequest(BaseModel):
    cpf: str = Field(..., min_length=1, max_length=32, description="CPF com ou sem pontuacao.")


class CPFResponse(BaseModel):
    valido: bool
    cpf_limpo: str
    cpf_formatado: str | None
    regiao_fiscal: str | None
    motivo: str | None


class CNPJRequest(BaseModel):
    cnpj: str = Field(..., min_length=1, max_length=32, description="CNPJ com ou sem pontuacao.")


class CNPJResponse(BaseModel):
    valido: bool
    cnpj_limpo: str
    cnpj_formatado: str | None
    raiz: str | None
    matriz: bool | None
    motivo: str | None


class LoteRequest(BaseModel):
    documentos: list[str] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Lista mista de ate 500 CPFs e/ou CNPJs para validacao e higienizacao.",
    )


class LoteItemResponse(BaseModel):
    entrada: str
    tipo: Literal["cpf", "cnpj", "desconhecido"]
    valido: bool
    documento_limpo: str
    documento_formatado: str | None
    motivo: str | None


class LoteResponse(BaseModel):
    total: int
    total_validos: int
    total_invalidos: int
    resultados: list[LoteItemResponse]


class PixPayloadRequest(BaseModel):
    chave: str = Field(..., min_length=1, max_length=77, description="Chave Pix (CPF, CNPJ, e-mail, telefone ou EVP).")
    nome_recebedor: str = Field(..., min_length=1, max_length=60, description="Nome do recebedor (normalizado para ate 25 caracteres ASCII).")
    cidade: str = Field(..., min_length=1, max_length=40, description="Cidade do recebedor (normalizada para ate 15 caracteres ASCII).")
    valor: Decimal | None = Field(default=None, gt=Decimal("0"), description="Valor opcional em BRL (ex: 49.90).")
    txid: str | None = Field(default="***", max_length=25, description="Identificador da cobranca (alfanumerico ate 25 chars ou '***').")
    descricao: str | None = Field(default=None, max_length=72, description="Descricao adicional opcional no bloco 26.")
    tipo_chave: Literal["auto", "cpf", "cnpj", "email", "telefone", "evp"] = Field(
        default="auto",
        description="Tipo explicito da chave Pix ou 'auto' para deteccao automatica.",
    )


class PixPayloadResponse(BaseModel):
    payload: str
    crc16: str
    tipo_chave: str
    chave_normalizada: str
    nome_normalizado: str
    cidade_normalizada: str
    txid: str
    valor_formatado: str | None
    tamanho: int


class EANRequest(BaseModel):
    codigo: str = Field(..., min_length=1, max_length=32, description="Codigo GTIN/EAN-13 (12/13 digitos) ou EAN-8 (7/8 digitos).")
    formato: Literal["auto", "ean8", "ean13"] = Field(
        default="auto",
        description="Formato esperado ou 'auto' para detectar por quantidade de digitos.",
    )


class EANResponse(BaseModel):
    valido: bool
    formato: Literal["EAN-8", "EAN-13", "desconhecido"]
    status: Literal["valido", "dv_invalido", "base_calculada", "formato_invalido"]
    codigo_limpo: str
    digito_verificador_informado: int | None
    digito_verificador_calculado: int | None
    codigo_sugerido: str | None
    prefixo_gs1: str | None
    motivo: str | None


class UsoResponse(BaseModel):
    cliente: str
    plano: str
    limite_diario: int
    usado_hoje: int
    restante_hoje: int
