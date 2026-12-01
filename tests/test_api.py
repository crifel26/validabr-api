"""Suite automatizada de testes da ValidaBR API, CLI e landing page estatica."""

from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from validabr.app import create_app
from validabr.pix import crc16_ccitt
from validabr.plans import PLANS
from validabr.storage import issue_api_key, revoke_api_key

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LANDING_PATH = PROJECT_ROOT / "landing" / "index.html"
CLI_SCRIPT = PROJECT_ROOT / "tools" / "gerar_chave.py"


class _AssetAuditParser(HTMLParser):
    """Audita tags HTML para garantir ausencia de CDNs e recursos externos."""

    def __init__(self) -> None:
        super().__init__()
        self.external_refs: list[tuple[str, str]] = []
        self.inline_scripts: list[str] = []
        self.inline_styles: list[str] = []
        self._in_script = False
        self._in_style = False
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag in {"script", "img", "iframe", "source", "video", "audio"} and attr_map.get("src"):
            self.external_refs.append((tag, str(attr_map["src"])))
        if tag == "link" and attr_map.get("href"):
            self.external_refs.append((tag, str(attr_map["href"])))
        if tag == "script" and not attr_map.get("src"):
            self._in_script = True
            self._buf = []
        if tag == "style":
            self._in_style = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_script or self._in_style:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_script:
            self.inline_scripts.append("".join(self._buf))
            self._in_script = False
            self._buf = []
        if tag == "style" and self._in_style:
            self.inline_styles.append("".join(self._buf))
            self._in_style = False
            self._buf = []


def _parse_emv_tlv(payload: str) -> dict[str, str]:
    """Decodifica tags EMV TLV sequenciais para validar estrutura do BR Code."""
    pos = 0
    tags: dict[str, str] = {}
    while pos < len(payload):
        tag = payload[pos : pos + 2]
        length = int(payload[pos + 2 : pos + 4])
        value = payload[pos + 4 : pos + 4 + length]
        assert len(value) == length, f"Tamanho invalido na tag {tag}"
        tags[tag] = value
        pos += 4 + length
    assert pos == len(payload)
    return tags


@pytest.fixture()
def api_env(tmp_path: Path):
    """Cria app isolado em banco SQLite temporario com chave Pro pronta."""
    db_file = tmp_path / "validabr_test.db"
    app = create_app(db_path=db_file, rapidapi_proxy_secret="")
    issued = issue_api_key(db_file, cliente="Cliente Teste", plano="pro")
    headers = {"X-API-Key": str(issued["api_key"])}
    with TestClient(app) as client:
        yield client, db_file, headers, str(issued["api_key"])


def test_health_and_root_landing(api_env) -> None:
    client, _, _, _ = api_env
    res_health = client.get("/health")
    assert res_health.status_code == 200
    body = res_health.json()
    assert body["status"] == "ok"
    assert body["servico"] == "ValidaBR API"
    assert body["banco_ok"] is True

    res_root = client.get("/")
    assert res_root.status_code == 200
    assert "text/html" in res_root.headers["content-type"]
    assert "ValidaBR API" in res_root.text


def test_auth_401_missing_invalid_and_revoked_key(api_env) -> None:
    client, db_file, _, raw_key = api_env
    protected_calls = [
        ("GET", "/v1/uso", None),
        ("POST", "/v1/validar/cpf", {"cpf": "52998224725"}),
        ("POST", "/v1/validar/cnpj", {"cnpj": "11222333000181"}),
        ("POST", "/v1/validar/lote", {"documentos": ["52998224725"]}),
        (
            "POST",
            "/v1/pix/payload",
            {"chave": "pix@suaempresa.com.br", "nome_recebedor": "Loja", "cidade": "SP"},
        ),
        ("POST", "/v1/validar/ean", {"codigo": "7891000315507"}),
    ]

    for method, path, payload in protected_calls:
        no_key = client.request(method, path, json=payload)
        assert no_key.status_code == 401

        bad_key = client.request(
            method, path, json=payload, headers={"X-API-Key": "vbr_live_chave_invalida"}
        )
        assert bad_key.status_code == 401

    # Mesmo com body malformado, rota protegida sem X-API-Key deve retornar 401
    malformed = client.post("/v1/validar/cpf", json={})
    assert malformed.status_code == 401

    assert revoke_api_key(db_file, raw_key) is True
    revoked_resp = client.post(
        "/v1/validar/cpf",
        json={"cpf": "52998224725"},
        headers={"X-API-Key": raw_key},
    )
    assert revoked_resp.status_code == 401


def test_validar_cpf_valid_and_invalid(api_env) -> None:
    client, _, headers, _ = api_env

    for raw in ("529.982.247-25", "52998224725", "  111.444.777-35 "):
        resp = client.post("/v1/validar/cpf", json={"cpf": raw}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["valido"] is True
        assert data["motivo"] is None
        assert len(data["cpf_limpo"]) == 11
        assert re.fullmatch(r"\d{3}\.\d{3}\.\d{3}-\d{2}", data["cpf_formatado"])
        assert data["regiao_fiscal"] is not None

    invalid_cases = [
        "52998224724",      # DV errado
        "11111111111",      # Todos iguais
        "000.000.000-00",   # Todos zeros
        "1234567890",       # 10 digitos
        "5299822472a",      # Caractere alfabetico
    ]
    for raw in invalid_cases:
        resp = client.post("/v1/validar/cpf", json={"cpf": raw}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["valido"] is False
        assert data["motivo"]


def test_validar_cnpj_valid_and_invalid(api_env) -> None:
    client, _, headers, _ = api_env

    resp_matriz = client.post(
        "/v1/validar/cnpj", json={"cnpj": "11.222.333/0001-81"}, headers=headers
    )
    assert resp_matriz.status_code == 200
    d1 = resp_matriz.json()
    assert d1["valido"] is True
    assert d1["cnpj_limpo"] == "11222333000181"
    assert d1["cnpj_formatado"] == "11.222.333/0001-81"
    assert d1["raiz"] == "11222333"
    assert d1["matriz"] is True

    resp_filial = client.post(
        "/v1/validar/cnpj", json={"cnpj": "11222333000262"}, headers=headers
    )
    assert resp_filial.status_code == 200
    d2 = resp_filial.json()
    assert d2["valido"] is True
    assert d2["matriz"] is False

    for invalid in ("11222333000180", "00000000000000", "112223330001", "1122233300018x"):
        resp = client.post("/v1/validar/cnpj", json={"cnpj": invalid}, headers=headers)
        assert resp.status_code == 200
        assert resp.json()["valido"] is False


def test_validar_lote_mixed_and_500_limit(api_env) -> None:
    client, _, headers, _ = api_env

    docs = [
        "529.982.247-25",
        "11.222.333/0001-81",
        "00000000000191",
        "111.111.111-11",
        "11222333000180",
        "123456",
    ]
    resp = client.post("/v1/validar/lote", json={"documentos": docs}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 6
    assert data["total_validos"] == 3
    assert data["total_invalidos"] == 3
    assert data["resultados"][0]["tipo"] == "cpf"
    assert data["resultados"][0]["documento_limpo"] == "52998224725"
    assert data["resultados"][1]["tipo"] == "cnpj"
    assert data["resultados"][5]["tipo"] == "desconhecido"

    # Limite maximo exato de 500 documentos aceito
    resp_500 = client.post(
        "/v1/validar/lote",
        json={"documentos": ["52998224725"] * 500},
        headers=headers,
    )
    assert resp_500.status_code == 200
    assert resp_500.json()["total"] == 500
    assert resp_500.json()["total_validos"] == 500

    # 501 documentos rejeitado com 422
    resp_501 = client.post(
        "/v1/validar/lote",
        json={"documentos": ["52998224725"] * 501},
        headers=headers,
    )
    assert resp_501.status_code == 422

    # Lote vazio rejeitado com 422
    resp_empty = client.post("/v1/validar/lote", json={"documentos": []}, headers=headers)
    assert resp_empty.status_code == 422


def test_pix_payload_bacen_emv_and_crc16(api_env) -> None:
    # Vetor oficial CRC16-CCITT-FALSE (0xFFFF, polinomio 0x1021)
    assert crc16_ccitt(b"123456789") == 0x29B1

    client, _, headers, _ = api_env
    resp = client.post(
        "/v1/pix/payload",
        json={
            "chave": "PIX@SuaEmpresa.com.br",
            "nome_recebedor": "Comércio Modelo São João Ltda",
            "cidade": "São Paulo",
            "valor": 49.90,
            "txid": "PEDIDO-1042",
            "descricao": "Assinatura mensal Pro",
        },
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    payload = data["payload"]

    # Verifica framing TLV completo e CRC16 exato
    tags = _parse_emv_tlv(payload)
    assert tags["00"] == "01"
    assert "br.gov.bcb.pix" in tags["26"]
    assert "pix@suaempresa.com.br" in tags["26"]
    assert tags["52"] == "0000"
    assert tags["53"] == "986"
    assert tags["54"] == "49.90"
    assert tags["58"] == "BR"
    assert len(tags["59"]) <= 25
    assert tags["59"] == "Comercio Modelo Sao Joao"
    assert tags["60"] == "Sao Paulo"
    assert tags["62"] == "0510PEDIDO1042"
    assert payload[-8:-4] == "6304"

    expected_crc = f"{crc16_ccitt(payload[:-4].encode('ascii')):04X}"
    assert data["crc16"] == expected_crc
    assert tags["63"] == expected_crc
    assert payload.endswith(expected_crc)

    # Sem valor -> sem tag 54, txid padrao ***
    resp_open = client.post(
        "/v1/pix/payload",
        json={
            "chave": "529.982.247-25",
            "nome_recebedor": "Loja Teste",
            "cidade": "Curitiba",
        },
        headers=headers,
    )
    assert resp_open.status_code == 200
    open_payload = resp_open.json()["payload"]
    open_tags = _parse_emv_tlv(open_payload)
    assert "54" not in open_tags
    assert open_tags["62"] == "0503***"
    assert resp_open.json()["chave_normalizada"] == "52998224725"
    assert resp_open.json()["tipo_chave"] == "cpf"

    # Chave invalida -> 422
    bad_pix = client.post(
        "/v1/pix/payload",
        json={"chave": "chave invalida com espacos", "nome_recebedor": "Loja", "cidade": "SP"},
        headers=headers,
    )
    assert bad_pix.status_code == 422


def test_validar_ean_13_and_ean_8(api_env) -> None:
    client, _, headers, _ = api_env

    # EAN-13 Brasil valido
    r1 = client.post("/v1/validar/ean", json={"codigo": "7891000315507"}, headers=headers)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["valido"] is True
    assert d1["formato"] == "EAN-13"
    assert d1["digito_verificador_calculado"] == 7
    assert d1["prefixo_gs1"] == "Brasil (GS1 789/790)"

    # EAN-13 com DV errado
    r2 = client.post("/v1/validar/ean", json={"codigo": "7891000315508"}, headers=headers)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["valido"] is False
    assert d2["status"] == "dv_invalido"
    assert d2["digito_verificador_informado"] == 8
    assert d2["digito_verificador_calculado"] == 7
    assert d2["codigo_sugerido"] == "7891000315507"

    # Base 12 digitos -> calcula DV
    r3 = client.post("/v1/validar/ean", json={"codigo": "789100031550"}, headers=headers)
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["valido"] is False
    assert d3["status"] == "base_calculada"
    assert d3["digito_verificador_calculado"] == 7
    assert d3["codigo_sugerido"] == "7891000315507"

    # EAN-8 valido e invalido
    r4 = client.post("/v1/validar/ean", json={"codigo": "73513537"}, headers=headers)
    assert r4.status_code == 200
    assert r4.json()["valido"] is True
    assert r4.json()["formato"] == "EAN-8"

    r5 = client.post("/v1/validar/ean", json={"codigo": "73513530"}, headers=headers)
    assert r5.status_code == 200
    assert r5.json()["valido"] is False
    assert r5.json()["codigo_sugerido"] == "73513537"


def test_rate_limit_429_exceeding_daily_quota(tmp_path: Path) -> None:
    db_file = tmp_path / "quota.db"
    app = create_app(db_path=db_file, rapidapi_proxy_secret="")

    # Confere cotas oficiais dos planos
    assert PLANS["free"].daily_limit == 100
    assert PLANS["pro"].daily_limit == 5000
    assert PLANS["pro"].monthly_price_brl == 39
    assert PLANS["business"].daily_limit == 50000
    assert PLANS["business"].monthly_price_brl == 119

    issued = issue_api_key(db_file, cliente="Conta Cota Baixa", plano="free", limite_diario=3)
    headers = {"X-API-Key": str(issued["api_key"])}

    with TestClient(app) as client:
        r1 = client.post("/v1/validar/cpf", json={"cpf": "52998224725"}, headers=headers)
        assert r1.status_code == 200
        assert r1.headers["X-RateLimit-Limit"] == "3"
        assert r1.headers["X-RateLimit-Remaining"] == "2"
        assert r1.headers["X-RateLimit-Plan"] == "free"

        r2 = client.post("/v1/validar/ean", json={"codigo": "73513537"}, headers=headers)
        assert r2.status_code == 200
        assert r2.headers["X-RateLimit-Remaining"] == "1"

        r3 = client.get("/v1/uso", headers=headers)
        assert r3.status_code == 200
        assert r3.headers["X-RateLimit-Remaining"] == "0"
        assert r3.json()["usado_hoje"] == 3
        assert r3.json()["restante_hoje"] == 0

        # 4a chamada excede o limite diario -> HTTP 429
        r4 = client.post("/v1/validar/cpf", json={"cpf": "52998224725"}, headers=headers)
        assert r4.status_code == 429
        assert r4.headers["X-RateLimit-Remaining"] == "0"
        assert int(r4.headers["Retry-After"]) >= 1


def test_rapidapi_proxy_secret_auth(tmp_path: Path) -> None:
    db_file = tmp_path / "rapidapi.db"
    app = create_app(db_path=db_file, rapidapi_proxy_secret="secret-rapidapi-test")

    with TestClient(app) as client:
        # Sem secret nem X-API-Key -> 401
        r_unauth = client.post("/v1/validar/cpf", json={"cpf": "52998224725"})
        assert r_unauth.status_code == 401

        # Secret incorreto -> 401
        r_bad = client.post(
            "/v1/validar/cpf",
            json={"cpf": "52998224725"},
            headers={"X-RapidAPI-Proxy-Secret": "errado", "X-RapidAPI-User": "dev1"},
        )
        assert r_bad.status_code == 401

        # Secret valido -> provisiona usuario no plano Pro (5000 req/dia)
        r_ok = client.post(
            "/v1/validar/cpf",
            json={"cpf": "52998224725"},
            headers={
                "X-RapidAPI-Proxy-Secret": "secret-rapidapi-test",
                "X-RapidAPI-User": "assinante_pro_01",
                "X-RapidAPI-Subscription": "PRO",
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.headers["X-RateLimit-Plan"] == "pro"
        assert r_ok.headers["X-RateLimit-Limit"] == "5000"


def test_cli_gerar_chave_end_to_end(tmp_path: Path) -> None:
    db_file = tmp_path / "cli_keys.db"
    cmd_issue = [
        sys.executable,
        str(CLI_SCRIPT),
        "--db",
        str(db_file),
        "--cliente",
        "Comercio Modelo CLI",
        "--plano",
        "business",
        "--json",
    ]
    proc = subprocess.run(cmd_issue, capture_output=True, text=True, check=True)
    issued = json.loads(proc.stdout)
    assert issued["plano"] == "business"
    assert issued["limite_diario"] == 50000
    assert issued["api_key"].startswith("vbr_live_")

    app = create_app(db_path=db_file, rapidapi_proxy_secret="")
    with TestClient(app) as client:
        resp = client.post(
            "/v1/validar/cnpj",
            json={"cnpj": "11.222.333/0001-81"},
            headers={"X-API-Key": issued["api_key"]},
        )
        assert resp.status_code == 200
        assert resp.headers["X-RateLimit-Plan"] == "business"
        assert resp.json()["valido"] is True

    cmd_list = [sys.executable, str(CLI_SCRIPT), "--db", str(db_file), "--listar", "--json"]
    listed = json.loads(subprocess.run(cmd_list, capture_output=True, text=True, check=True).stdout)
    assert len(listed) == 1
    assert listed[0]["usado_hoje"] == 1
    assert listed[0]["ativo"] == 1

    cmd_revoke = [
        sys.executable,
        str(CLI_SCRIPT),
        "--db",
        str(db_file),
        "--revogar",
        str(issued["id"]),
        "--json",
    ]
    revoked = json.loads(subprocess.run(cmd_revoke, capture_output=True, text=True, check=True).stdout)
    assert revoked["revogada"] is True

    with TestClient(app) as client:
        denied = client.post(
            "/v1/validar/cnpj",
            json={"cnpj": "11.222.333/0001-81"},
            headers={"X-API-Key": issued["api_key"]},
        )
        assert denied.status_code == 401


def test_landing_page_security_zero_cdn_and_js_syntax(tmp_path: Path) -> None:
    html = LANDING_PATH.read_text(encoding="utf-8")

    # Garante precos e planos consistentes
    assert "R$ 39/mês" in html
    assert "R$ 119/mês" in html
    assert "100 requisições/dia" in html

    # Proibicao estrita de sinks XSS legados
    lowered = html.lower()
    assert "innerhtml" not in lowered
    assert "outerhtml" not in lowered
    assert "document.write" not in lowered

    parser = _AssetAuditParser()
    parser.feed(html)
    assert parser.external_refs == [], f"Referencias externas nao permitidas: {parser.external_refs}"
    assert len(parser.inline_styles) == 1
    assert "@import" not in parser.inline_styles[0].lower()
    assert "http://" not in parser.inline_styles[0].lower()
    assert "https://" not in parser.inline_styles[0].lower()
    assert len(parser.inline_scripts) == 1

    # Valida sintaxe do JavaScript embutido com Node.js (se disponivel no ambiente)
    if shutil.which("node"):
        js_file = tmp_path / "landing_inline.js"
        js_file.write_text(parser.inline_scripts[0], encoding="utf-8")
        syntax_check = subprocess.run(
            ["node", "--check", str(js_file)],
            capture_output=True,
            text=True,
        )
        assert syntax_check.returncode == 0, f"Erro de sintaxe JS: {syntax_check.stderr}"
