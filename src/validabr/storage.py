"""Persistencia SQLite para API keys, planos e controle atomico de cota diaria."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3

from validabr.plans import get_plan


def get_default_db_path() -> Path:
    """Resolve o caminho do banco SQLite via VALIDABR_DB_PATH ou padrao local."""
    env_path = os.getenv("VALIDABR_DB_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return Path("data") / "validabr.db"


def hash_api_key(raw_key: str) -> str:
    """Gera hash SHA-256 irreversivel da chave de API para armazenamento seguro."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _connect(db_path: Path | str) -> sqlite3.Connection:
    """Abre conexao SQLite com timeout e foreign keys habilitadas."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str) -> None:
    """Cria as tabelas api_keys e uso_diario caso ainda nao existam."""
    with closing(_connect(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key_hash TEXT NOT NULL UNIQUE,
                key_prefix TEXT NOT NULL,
                cliente TEXT NOT NULL,
                email TEXT,
                plano TEXT NOT NULL,
                limite_diario INTEGER NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS uso_diario (
                key_id INTEGER NOT NULL,
                data_utc TEXT NOT NULL,
                requisicoes INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (key_id, data_utc),
                FOREIGN KEY (key_id) REFERENCES api_keys(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash);
            """
        )


def check_db_health(db_path: Path | str) -> bool:
    """Executa verificacao leve de leitura no banco SQLite."""
    try:
        with closing(_connect(db_path)) as conn:
            row = conn.execute("SELECT 1").fetchone()
            return row is not None and row[0] == 1
    except sqlite3.Error:
        return False


def _utc_today_and_reset() -> tuple[str, int]:
    """Retorna a data UTC corrente (YYYY-MM-DD) e segundos restantes ate meia-noite UTC."""
    now = datetime.now(timezone.utc)
    next_midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    retry_after = max(1, int((next_midnight - now).total_seconds()))
    return now.strftime("%Y-%m-%d"), retry_after


class AuthError(Exception):
    """Erro de autenticacao por chave ausente, invalida ou revogada."""


@dataclass(frozen=True)
class RateLimitError(Exception):
    """Erro de cota diaria excedida."""

    limit: int
    plan: str
    retry_after: int


@dataclass(frozen=True)
class UsageContext:
    """Contexto autenticado e saldo de cota apos consumo da requisicao atual."""

    key_id: int
    cliente: str
    plano: str
    limite_diario: int
    usado_hoje: int
    restante_hoje: int


def issue_api_key(
    db_path: Path | str,
    *,
    cliente: str,
    plano: str = "pro",
    email: str | None = None,
    limite_diario: int | None = None,
    raw_key_override: str | None = None,
) -> dict[str, object]:
    """Emite e grava uma nova chave de API associada a um plano comercial."""
    cliente_clean = cliente.strip()
    if not cliente_clean:
        raise ValueError("Nome do cliente nao pode ser vazio.")

    spec = get_plan(plano)
    limit = limite_diario if limite_diario is not None else spec.daily_limit
    if limit <= 0:
        raise ValueError("limite_diario deve ser maior que zero.")

    raw_key = raw_key_override or f"vbr_live_{secrets.token_urlsafe(24)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:16]
    created_at = datetime.now(timezone.utc).isoformat()
    email_clean = email.strip() if email and email.strip() else None

    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                """
                INSERT INTO api_keys (
                    key_hash, key_prefix, cliente, email, plano, limite_diario, ativo, criado_em
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (key_hash, key_prefix, cliente_clean, email_clean, spec.code, limit, created_at),
            )
            key_id = int(cursor.lastrowid)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    return {
        "id": key_id,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "cliente": cliente_clean,
        "email": email_clean,
        "plano": spec.code,
        "limite_diario": limit,
        "preco_mensal_brl": spec.monthly_price_brl,
        "criado_em": created_at,
    }


def list_api_keys(db_path: Path | str) -> list[dict[str, object]]:
    """Lista todas as chaves emitidas com o consumo do dia atual (sem expor segredo)."""
    init_db(db_path)
    today, _ = _utc_today_and_reset()
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT k.id, k.key_prefix, k.cliente, k.email, k.plano,
                   k.limite_diario, k.ativo, k.criado_em,
                   COALESCE(u.requisicoes, 0) AS usado_hoje
            FROM api_keys k
            LEFT JOIN uso_diario u ON u.key_id = k.id AND u.data_utc = ?
            ORDER BY k.id ASC
            """,
            (today,),
        ).fetchall()
        return [dict(row) for row in rows]


def revoke_api_key(db_path: Path | str, identifier: str) -> bool:
    """Revoga uma API key por ID numerico, prefixo ou chave completa."""
    init_db(db_path)
    ident = identifier.strip()
    with closing(_connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if ident.isdigit():
                cur = conn.execute(
                    "UPDATE api_keys SET ativo = 0 WHERE id = ? AND ativo = 1",
                    (int(ident),),
                )
            elif ident.startswith("vbr_"):
                cur = conn.execute(
                    "UPDATE api_keys SET ativo = 0 WHERE (key_hash = ? OR key_prefix = ?) AND ativo = 1",
                    (hash_api_key(ident), ident),
                )
            else:
                cur = conn.execute(
                    "UPDATE api_keys SET ativo = 0 WHERE key_prefix = ? AND ativo = 1",
                    (ident,),
                )
            conn.execute("COMMIT")
            return cur.rowcount > 0
        except Exception:
            conn.execute("ROLLBACK")
            raise


def _consume_daily_quota(
    conn: sqlite3.Connection,
    *,
    key_id: int,
    cliente: str,
    plan: str,
    limit: int,
    today: str,
    retry_after: int,
) -> UsageContext:
    """Verifica e incrementa atomicamente o contador diario dentro de transacao ativa."""
    conn.execute(
        """
        INSERT INTO uso_diario (key_id, data_utc, requisicoes)
        VALUES (?, ?, 0)
        ON CONFLICT(key_id, data_utc) DO NOTHING
        """,
        (key_id, today),
    )
    usage_row = conn.execute(
        "SELECT requisicoes FROM uso_diario WHERE key_id = ? AND data_utc = ?",
        (key_id, today),
    ).fetchone()
    current = int(usage_row["requisicoes"]) if usage_row else 0

    if current >= limit:
        conn.execute("COMMIT")
        raise RateLimitError(limit=limit, plan=plan, retry_after=retry_after)

    new_count = current + 1
    conn.execute(
        "UPDATE uso_diario SET requisicoes = ? WHERE key_id = ? AND data_utc = ?",
        (new_count, key_id, today),
    )
    conn.execute("COMMIT")

    return UsageContext(
        key_id=key_id,
        cliente=cliente,
        plano=plan,
        limite_diario=limit,
        usado_hoje=new_count,
        restante_hoje=max(0, limit - new_count),
    )


def authenticate_and_consume(
    db_path: Path | str,
    raw_key: str | None,
) -> UsageContext:
    """Valida X-API-Key e incrementa atomicamente o contador diario em SQLite."""
    if not raw_key or not raw_key.strip():
        raise AuthError("Header X-API-Key obrigatorio.")

    key_hash = hash_api_key(raw_key.strip())
    today, retry_after = _utc_today_and_reset()

    with closing(_connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                """
                SELECT id, cliente, plano, limite_diario, ativo
                FROM api_keys
                WHERE key_hash = ?
                """,
                (key_hash,),
            ).fetchone()

            if row is None or int(row["ativo"]) != 1:
                conn.execute("COMMIT")
                raise AuthError("API Key invalida ou revogada.")

            return _consume_daily_quota(
                conn,
                key_id=int(row["id"]),
                cliente=str(row["cliente"]),
                plan=str(row["plano"]),
                limit=int(row["limite_diario"]),
                today=today,
                retry_after=retry_after,
            )
        except (AuthError, RateLimitError):
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise


def authenticate_rapidapi_user(
    db_path: Path | str,
    *,
    rapidapi_user: str,
    rapidapi_plan: str,
) -> UsageContext:
    """Provisiona (se necessario) e contabiliza cota para requisicao autenticada via RapidAPI."""
    synthetic_key = f"rapidapi_user::{rapidapi_user.strip()}"
    key_hash = hash_api_key(synthetic_key)
    spec = get_plan(rapidapi_plan)
    today, retry_after = _utc_today_and_reset()
    now_iso = datetime.now(timezone.utc).isoformat()

    with closing(_connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT id, cliente, plano, limite_diario, ativo FROM api_keys WHERE key_hash = ?",
                (key_hash,),
            ).fetchone()

            if row is None:
                cursor = conn.execute(
                    """
                    INSERT INTO api_keys (
                        key_hash, key_prefix, cliente, email, plano, limite_diario, ativo, criado_em
                    ) VALUES (?, ?, ?, NULL, ?, ?, 1, ?)
                    """,
                    (
                        key_hash,
                        "rapidapi",
                        f"RapidAPI:{rapidapi_user.strip()}",
                        spec.code,
                        spec.daily_limit,
                        now_iso,
                    ),
                )
                key_id = int(cursor.lastrowid)
                limit = spec.daily_limit
                plan = spec.code
                cliente = f"RapidAPI:{rapidapi_user.strip()}"
            else:
                if int(row["ativo"]) != 1:
                    conn.execute("COMMIT")
                    raise AuthError("Assinatura RapidAPI suspensa.")
                key_id = int(row["id"])
                limit = spec.daily_limit
                plan = spec.code
                cliente = str(row["cliente"])
                if str(row["plano"]) != plan or int(row["limite_diario"]) != limit:
                    conn.execute(
                        "UPDATE api_keys SET plano = ?, limite_diario = ? WHERE id = ?",
                        (plan, limit, key_id),
                    )

            return _consume_daily_quota(
                conn,
                key_id=key_id,
                cliente=cliente,
                plan=plan,
                limit=limit,
                today=today,
                retry_after=retry_after,
            )
        except (AuthError, RateLimitError):
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise
