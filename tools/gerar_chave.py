"""CLI administrativo para emitir, listar e revogar chaves de API de clientes pagantes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from validabr.plans import PLANS  # noqa: E402
from validabr.storage import (  # noqa: E402
    get_default_db_path,
    issue_api_key,
    list_api_keys,
    revoke_api_key,
)


def build_parser() -> argparse.ArgumentParser:
    """Constroi o parser de argumentos da CLI administrativa."""
    parser = argparse.ArgumentParser(
        description="Gerencia chaves de acesso e planos da ValidaBR API."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Caminho do arquivo SQLite (padrao: VALIDABR_DB_PATH ou data/validabr.db).",
    )
    parser.add_argument("--cliente", help="Nome do cliente ou empresa para emissao de chave.")
    parser.add_argument(
        "--plano",
        choices=tuple(PLANS.keys()),
        default="pro",
        help="Plano da assinatura (padrao: pro).",
    )
    parser.add_argument("--email", default=None, help="E-mail de contato do cliente (opcional).")
    parser.add_argument(
        "--limite",
        type=int,
        default=None,
        help="Sobrescreve o limite diario padrao do plano (opcional).",
    )
    parser.add_argument(
        "--listar",
        action="store_true",
        help="Lista chaves cadastradas e uso diario.",
    )
    parser.add_argument(
        "--revogar",
        default=None,
        help="Revoga uma chave por ID numerico, prefixo ou valor completo.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime saida estruturada em JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Executa a operacao solicitada na CLI e retorna codigo de saida."""
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = args.db if args.db is not None else get_default_db_path()

    if args.listar:
        keys = list_api_keys(db_path)
        if args.json:
            print(json.dumps(keys, ensure_ascii=False, indent=2))
        elif not keys:
            print("Nenhuma chave cadastrada.")
        else:
            for item in keys:
                status = "ATIVA" if item["ativo"] else "REVOGADA"
                print(
                    f"[{item['id']}] {item['key_prefix']}... | {item['cliente']} | "
                    f"plano={item['plano']} | uso={item['usado_hoje']}/{item['limite_diario']} | {status}"
                )
        return 0

    if args.revogar:
        revoked = revoke_api_key(db_path, args.revogar)
        if args.json:
            print(json.dumps({"revogada": revoked, "identificador": args.revogar}))
        else:
            print("Chave revogada com sucesso." if revoked else "Nenhuma chave ativa encontrada.")
        return 0 if revoked else 1

    if not args.cliente:
        parser.error("Informe --cliente para emitir uma nova chave, ou use --listar / --revogar.")

    issued = issue_api_key(
        db_path,
        cliente=args.cliente,
        plano=args.plano,
        email=args.email,
        limite_diario=args.limite,
    )
    if args.json:
        print(json.dumps(issued, ensure_ascii=False, indent=2))
    else:
        print("=== Chave ValidaBR Emitida ===")
        print(f"ID:             {issued['id']}")
        print(f"Cliente:        {issued['cliente']}")
        print(f"Plano:          {issued['plano']} (R$ {issued['preco_mensal_brl']}/mes)")
        print(f"Limite diario:  {issued['limite_diario']} req/dia")
        print(f"X-API-Key:      {issued['api_key']}")
        print("Guarde esta chave agora; apenas o hash SHA-256 fica salvo no banco.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
