"""Gerador deterministico de payload Pix Copia e Cola estatico (BACEN EMV QR Code)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata

from validabr.validators import sanitize_digits, validate_cnpj, validate_cpf

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_PHONE_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_NUMERIC_KEY_RE = re.compile(r"^[\d.\-/\s]+$")


def crc16_ccitt(data: bytes) -> int:
    """Calcula CRC16-CCITT-FALSE (polinomio 0x1021, inicial 0xFFFF) exigido pelo BACEN."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _emv_tlv(tag: str, value: str) -> str:
    """Formata um campo EMV TLV (Tag 2 digitos + Tamanho 2 digitos + Valor)."""
    if len(value) > 99:
        raise ValueError(f"Campo EMV tag '{tag}' excede 99 caracteres ({len(value)}).")
    return f"{tag}{len(value):02d}{value}"


def normalize_ascii_text(text: str, max_len: int, field_name: str) -> str:
    """Remove acentos e caracteres fora da faixa ASCII imprimivel, limitando o tamanho."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_chars = [
        ch
        for ch in decomposed
        if unicodedata.category(ch) != "Mn" and 32 <= ord(ch) <= 126
    ]
    cleaned = re.sub(r"\s+", " ", "".join(ascii_chars)).strip()
    if not cleaned:
        raise ValueError(f"Campo '{field_name}' nao pode ficar vazio apos higienizacao.")
    return cleaned[:max_len].strip()


def normalize_pix_key(chave: str, tipo_chave: str = "auto") -> tuple[str, str]:
    """Valida e normaliza a chave Pix segundo as regras do Diretorio Pix (BACEN)."""
    raw = chave.strip()
    if not raw:
        raise ValueError("Chave Pix nao pode ser vazia.")
    if len(raw) > 77:
        raise ValueError("Chave Pix excede o limite maximo de 77 caracteres.")

    mode = tipo_chave.strip().lower()
    if mode not in {"auto", "cpf", "cnpj", "email", "telefone", "evp"}:
        raise ValueError(f"Tipo de chave Pix invalido: '{tipo_chave}'.")

    if mode == "email" or (mode == "auto" and "@" in raw):
        lowered = raw.lower()
        if not _EMAIL_RE.fullmatch(lowered):
            raise ValueError("Chave Pix de e-mail invalida.")
        return lowered, "email"

    if mode == "evp" or (mode == "auto" and _UUID_RE.fullmatch(raw)):
        lowered = raw.lower()
        if not _UUID_RE.fullmatch(lowered):
            raise ValueError("Chave aleatoria (EVP) deve ser um UUID valido.")
        return lowered, "evp"

    if mode == "telefone" or (mode == "auto" and (raw.startswith("+") or "(" in raw or ")" in raw)):
        compact = re.sub(r"[\s\-()]", "", raw)
        if not compact.startswith("+"):
            digits_only = re.sub(r"\D", "", compact)
            if len(digits_only) in (10, 11):
                compact = f"+55{digits_only}"
            else:
                compact = f"+{digits_only}"
        if not _PHONE_E164_RE.fullmatch(compact):
            raise ValueError("Chave telefone invalida; utilize formato E.164 (ex: +5511999999999).")
        return compact, "telefone"

    if mode == "cpf":
        res = validate_cpf(raw)
        if not res["valido"]:
            raise ValueError(f"Chave CPF invalida: {res['motivo']}")
        return str(res["cpf_limpo"]), "cpf"

    if mode == "cnpj":
        res = validate_cnpj(raw)
        if not res["valido"]:
            raise ValueError(f"Chave CNPJ invalida: {res['motivo']}")
        return str(res["cnpj_limpo"]), "cnpj"

    # Modo auto numerico (CPF ou CNPJ higienizado)
    if _NUMERIC_KEY_RE.fullmatch(raw):
        digits, ok = sanitize_digits(raw)
        if ok and len(digits) == 11:
            return digits, "cpf"
        if ok and len(digits) == 14:
            return digits, "cnpj"
        raise ValueError(
            "Chave numerica deve conter 11 digitos (CPF), 14 digitos (CNPJ) ou prefixo '+' para telefone."
        )

    raise ValueError("Formato de chave Pix nao reconhecido.")


def normalize_txid(txid: str | None) -> str:
    """Higieniza o identificador de transacao (txid) para o padrao BACEN estatico."""
    if txid is None:
        return "***"
    stripped = txid.strip()
    if not stripped or stripped == "***":
        return "***"
    decomposed = unicodedata.normalize("NFKD", stripped)
    alnum = "".join(
        ch for ch in decomposed
        if unicodedata.category(ch) != "Mn" and ch.isascii() and ch.isalnum()
    )
    if not alnum:
        raise ValueError("txid deve conter apenas letras e numeros ASCII (ou '***').")
    if len(alnum) > 25:
        raise ValueError("txid deve conter no maximo 25 caracteres alfanumericos.")
    return alnum


def format_pix_amount(valor: Decimal | float | int | str | None) -> str | None:
    """Valida e formata o valor monetario em BRL com duas casas decimais."""
    if valor is None:
        return None
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Valor monetario Pix invalido.") from exc
    if dec <= Decimal("0.00"):
        raise ValueError("Valor do Pix deve ser maior que zero quando informado.")
    if dec > Decimal("9999999.99"):
        raise ValueError("Valor do Pix excede o limite suportado pelo payload.")
    return f"{dec:.2f}"


def build_pix_payload(
    *,
    chave: str,
    nome_recebedor: str,
    cidade: str,
    valor: Decimal | float | int | str | None = None,
    txid: str | None = "***",
    descricao: str | None = None,
    tipo_chave: str = "auto",
) -> dict[str, object]:
    """Constroi o payload completo Pix Copia e Cola estatico (EMV + CRC16-CCITT 0xFFFF)."""
    chave_norm, detected_type = normalize_pix_key(chave, tipo_chave=tipo_chave)
    nome_norm = normalize_ascii_text(nome_recebedor, max_len=25, field_name="nome_recebedor")
    cidade_norm = normalize_ascii_text(cidade, max_len=15, field_name="cidade")
    txid_norm = normalize_txid(txid)
    valor_fmt = format_pix_amount(valor)

    merchant_parts = [
        _emv_tlv("00", "br.gov.bcb.pix"),
        _emv_tlv("01", chave_norm),
    ]
    if descricao is not None and descricao.strip():
        desc_norm = normalize_ascii_text(descricao, max_len=72, field_name="descricao")
        merchant_parts.append(_emv_tlv("02", desc_norm))

    merchant_account_info = "".join(merchant_parts)
    if len(merchant_account_info) > 99:
        raise ValueError(
            "Soma de chave e descricao no bloco 26 excede o limite EMV de 99 caracteres."
        )

    blocks = [
        _emv_tlv("00", "01"),
        _emv_tlv("26", merchant_account_info),
        _emv_tlv("52", "0000"),
        _emv_tlv("53", "986"),
    ]
    if valor_fmt is not None:
        blocks.append(_emv_tlv("54", valor_fmt))
    blocks.extend(
        [
            _emv_tlv("58", "BR"),
            _emv_tlv("59", nome_norm),
            _emv_tlv("60", cidade_norm),
            _emv_tlv("62", _emv_tlv("05", txid_norm)),
        ]
    )

    payload_without_crc = "".join(blocks) + "6304"
    crc_value = crc16_ccitt(payload_without_crc.encode("ascii"))
    crc_hex = f"{crc_value:04X}"
    full_payload = f"{payload_without_crc}{crc_hex}"

    return {
        "payload": full_payload,
        "crc16": crc_hex,
        "tipo_chave": detected_type,
        "chave_normalizada": chave_norm,
        "nome_normalizado": nome_norm,
        "cidade_normalizada": cidade_norm,
        "txid": txid_norm,
        "valor_formatado": valor_fmt,
        "tamanho": len(full_payload),
    }
