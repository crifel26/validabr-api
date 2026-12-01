"""Validadores matematicos deterministicos para CPF, CNPJ, lote misto e GTIN/EAN."""

from __future__ import annotations

import re
from typing import Sequence

_DOC_ALLOWED_CHARS = re.compile(r"^[\d\s.\-/]+$")
_EAN_ALLOWED_CHARS = re.compile(r"^[\d\s\-]+$")

_CPF_FISCAL_REGIONS: dict[str, str] = {
    "0": "RS",
    "1": "DF, GO, MS, MT, TO",
    "2": "AC, AM, AP, PA, RO, RR",
    "3": "CE, MA, PI",
    "4": "AL, PB, PE, RN",
    "5": "BA, SE",
    "6": "MG",
    "7": "ES, RJ",
    "8": "SP",
    "9": "PR, SC",
}

_CPF_WEIGHTS_1 = (10, 9, 8, 7, 6, 5, 4, 3, 2)
_CPF_WEIGHTS_2 = (11, 10, 9, 8, 7, 6, 5, 4, 3, 2)
_CNPJ_WEIGHTS_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_CNPJ_WEIGHTS_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def sanitize_digits(raw: str, pattern: re.Pattern[str] = _DOC_ALLOWED_CHARS) -> tuple[str, bool]:
    """Extrai digitos de uma string e indica se nao havia caracteres proibidos."""
    stripped = raw.strip()
    if not stripped:
        return "", False
    chars_valid = bool(pattern.fullmatch(stripped))
    digits = re.sub(r"\D", "", stripped)
    return digits, chars_valid


def _mod11_dv(digits: str, weights: Sequence[int]) -> int:
    """Calcula um digito verificador modulo 11 usado em CPF e CNPJ."""
    total = sum(int(ch) * w for ch, w in zip(digits, weights))
    remainder = total % 11
    return 0 if remainder < 2 else 11 - remainder


def _has_valid_mod11_dvs(
    digits: str,
    base_len: int,
    weights_1: Sequence[int],
    weights_2: Sequence[int],
) -> bool:
    """Verifica os dois digitos verificadores modulo 11 de CPF ou CNPJ."""
    dv1 = _mod11_dv(digits[:base_len], weights_1)
    dv2 = _mod11_dv(digits[: base_len + 1], weights_2)
    return int(digits[base_len]) == dv1 and int(digits[base_len + 1]) == dv2


def format_cpf(digits: str) -> str:
    """Formata 11 digitos no padrao 000.000.000-00."""
    return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"


def format_cnpj(digits: str) -> str:
    """Formata 14 digitos no padrao 00.000.000/0000-00."""
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def validate_cpf(raw: str) -> dict[str, object]:
    """Valida matematicamente um CPF e retorna versoes higienizada e formatada."""
    digits, chars_valid = sanitize_digits(raw)
    if not chars_valid:
        return {
            "valido": False,
            "cpf_limpo": digits,
            "cpf_formatado": None,
            "regiao_fiscal": None,
            "motivo": "CPF vazio ou com caracteres invalidos.",
        }
    if len(digits) != 11:
        return {
            "valido": False,
            "cpf_limpo": digits,
            "cpf_formatado": None,
            "regiao_fiscal": None,
            "motivo": f"CPF deve conter exatamente 11 digitos (recebido: {len(digits)}).",
        }
    formatted = format_cpf(digits)
    if len(set(digits)) == 1:
        return {
            "valido": False,
            "cpf_limpo": digits,
            "cpf_formatado": formatted,
            "regiao_fiscal": None,
            "motivo": "CPF com todos os digitos repetidos e invalido.",
        }
    if not _has_valid_mod11_dvs(digits, 9, _CPF_WEIGHTS_1, _CPF_WEIGHTS_2):
        return {
            "valido": False,
            "cpf_limpo": digits,
            "cpf_formatado": formatted,
            "regiao_fiscal": None,
            "motivo": "Digitos verificadores do CPF invalidos.",
        }
    return {
        "valido": True,
        "cpf_limpo": digits,
        "cpf_formatado": formatted,
        "regiao_fiscal": _CPF_FISCAL_REGIONS[digits[8]],
        "motivo": None,
    }


def validate_cnpj(raw: str) -> dict[str, object]:
    """Valida matematicamente um CNPJ e retorna raiz, matriz/filial e formatacao."""
    digits, chars_valid = sanitize_digits(raw)
    if not chars_valid:
        return {
            "valido": False,
            "cnpj_limpo": digits,
            "cnpj_formatado": None,
            "raiz": None,
            "matriz": None,
            "motivo": "CNPJ vazio ou com caracteres invalidos.",
        }
    if len(digits) != 14:
        return {
            "valido": False,
            "cnpj_limpo": digits,
            "cnpj_formatado": None,
            "raiz": None,
            "matriz": None,
            "motivo": f"CNPJ deve conter exatamente 14 digitos (recebido: {len(digits)}).",
        }
    formatted = format_cnpj(digits)
    if len(set(digits)) == 1:
        return {
            "valido": False,
            "cnpj_limpo": digits,
            "cnpj_formatado": formatted,
            "raiz": None,
            "matriz": None,
            "motivo": "CNPJ com todos os digitos repetidos e invalido.",
        }
    if not _has_valid_mod11_dvs(digits, 12, _CNPJ_WEIGHTS_1, _CNPJ_WEIGHTS_2):
        return {
            "valido": False,
            "cnpj_limpo": digits,
            "cnpj_formatado": formatted,
            "raiz": None,
            "matriz": None,
            "motivo": "Digitos verificadores do CNPJ invalidos.",
        }
    return {
        "valido": True,
        "cnpj_limpo": digits,
        "cnpj_formatado": formatted,
        "raiz": digits[:8],
        "matriz": digits[8:12] == "0001",
        "motivo": None,
    }


def validate_document_auto(raw: str) -> dict[str, object]:
    """Detecta automaticamente CPF (11 digitos) ou CNPJ (14 digitos) para validacao em lote."""
    digits, chars_valid = sanitize_digits(raw)
    if chars_valid and len(digits) == 11:
        res = validate_cpf(raw)
        return {
            "entrada": raw,
            "tipo": "cpf",
            "valido": res["valido"],
            "documento_limpo": res["cpf_limpo"],
            "documento_formatado": res["cpf_formatado"],
            "motivo": res["motivo"],
        }
    if chars_valid and len(digits) == 14:
        res = validate_cnpj(raw)
        return {
            "entrada": raw,
            "tipo": "cnpj",
            "valido": res["valido"],
            "documento_limpo": res["cnpj_limpo"],
            "documento_formatado": res["cnpj_formatado"],
            "motivo": res["motivo"],
        }
    motivo = (
        "Documento vazio ou com caracteres invalidos."
        if not chars_valid
        else f"Comprimento invalido ({len(digits)} digitos); esperado 11 (CPF) ou 14 (CNPJ)."
    )
    return {
        "entrada": raw,
        "tipo": "desconhecido",
        "valido": False,
        "documento_limpo": digits,
        "documento_formatado": None,
        "motivo": motivo,
    }


def compute_gs1_check_digit(base_digits: str) -> int:
    """Calcula o digito verificador GS1 Modulo 10 (valido para EAN-8 e EAN-13)."""
    total = sum(
        int(ch) * (3 if idx % 2 == 0 else 1)
        for idx, ch in enumerate(reversed(base_digits))
    )
    return (10 - (total % 10)) % 10


def _gs1_prefix_label(digits: str) -> str | None:
    """Identifica o pais/bloco GS1 para codigos EAN-13 completos ou base de 12 digitos."""
    if len(digits) < 3:
        return None
    prefix = int(digits[:3])
    if prefix in (789, 790):
        return "Brasil (GS1 789/790)"
    if 200 <= prefix <= 299:
        return "Uso interno / loja (GS1 200-299)"
    if prefix in (978, 979):
        return "ISBN / Livros (GS1 978/979)"
    if prefix == 977:
        return "ISSN / Periodicos (GS1 977)"
    if 0 <= prefix <= 139:
        return "EUA / Canada (GS1)"
    if 300 <= prefix <= 379:
        return "Franca (GS1)"
    if 400 <= prefix <= 440:
        return "Alemanha (GS1)"
    if (450 <= prefix <= 459) or (490 <= prefix <= 499):
        return "Japao (GS1)"
    if 500 <= prefix <= 509:
        return "Reino Unido (GS1)"
    if prefix == 560:
        return "Portugal (GS1)"
    if 690 <= prefix <= 699:
        return "China (GS1)"
    if prefix == 779:
        return "Argentina (GS1)"
    if prefix == 780:
        return "Chile (GS1)"
    if 800 <= prefix <= 839:
        return "Italia (GS1)"
    if 840 <= prefix <= 849:
        return "Espanha (GS1)"
    return "Internacional (GS1)"


def validate_ean(raw: str, formato: str = "auto") -> dict[str, object]:
    """Valida e/ou calcula o digito verificador de codigos GTIN/EAN-13 e EAN-8."""
    digits, chars_valid = sanitize_digits(raw, pattern=_EAN_ALLOWED_CHARS)
    if not chars_valid:
        return {
            "valido": False,
            "formato": "desconhecido",
            "status": "formato_invalido",
            "codigo_limpo": digits,
            "digito_verificador_informado": None,
            "digito_verificador_calculado": None,
            "codigo_sugerido": None,
            "prefixo_gs1": None,
            "motivo": "Codigo EAN vazio ou com caracteres invalidos.",
        }

    expected_lengths = {
        "ean8": (7, 8, "EAN-8"),
        "ean13": (12, 13, "EAN-13"),
    }

    if formato == "auto":
        if len(digits) in (7, 8):
            selected = "ean8"
        elif len(digits) in (12, 13):
            selected = "ean13"
        else:
            return {
                "valido": False,
                "formato": "desconhecido",
                "status": "formato_invalido",
                "codigo_limpo": digits,
                "digito_verificador_informado": None,
                "digito_verificador_calculado": None,
                "codigo_sugerido": None,
                "prefixo_gs1": None,
                "motivo": (
                    f"Comprimento invalido ({len(digits)} digitos). "
                    "Informe 7/8 digitos (EAN-8) ou 12/13 digitos (EAN-13)."
                ),
            }
    elif formato in expected_lengths:
        selected = formato
    else:
        raise ValueError(f"Formato EAN nao suportado: {formato}")

    base_len, full_len, label = expected_lengths[selected]
    if len(digits) not in (base_len, full_len):
        return {
            "valido": False,
            "formato": label,
            "status": "formato_invalido",
            "codigo_limpo": digits,
            "digito_verificador_informado": None,
            "digito_verificador_calculado": None,
            "codigo_sugerido": None,
            "prefixo_gs1": None,
            "motivo": f"{label} exige {full_len} digitos (ou {base_len} sem DV); recebido {len(digits)}.",
        }

    prefix_gs1 = _gs1_prefix_label(digits) if selected == "ean13" else None

    if len(digits) == base_len:
        calc_dv = compute_gs1_check_digit(digits)
        suggested = f"{digits}{calc_dv}"
        return {
            "valido": False,
            "formato": label,
            "status": "base_calculada",
            "codigo_limpo": digits,
            "digito_verificador_informado": None,
            "digito_verificador_calculado": calc_dv,
            "codigo_sugerido": suggested,
            "prefixo_gs1": prefix_gs1,
            "motivo": (
                f"Codigo base de {base_len} digitos sem digito verificador; "
                f"codigo {label} completo sugerido: {suggested}."
            ),
        }

    base = digits[:-1]
    informed_dv = int(digits[-1])
    calc_dv = compute_gs1_check_digit(base)
    suggested = f"{base}{calc_dv}"
    is_valid = informed_dv == calc_dv

    return {
        "valido": is_valid,
        "formato": label,
        "status": "valido" if is_valid else "dv_invalido",
        "codigo_limpo": digits,
        "digito_verificador_informado": informed_dv,
        "digito_verificador_calculado": calc_dv,
        "codigo_sugerido": suggested,
        "prefixo_gs1": prefix_gs1,
        "motivo": (
            None
            if is_valid
            else f"Digito verificador invalido: informado {informed_dv}, esperado {calc_dv}."
        ),
    }
