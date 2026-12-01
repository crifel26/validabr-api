"""ValidaBR API — Micro-SaaS deterministico para validacao fiscal/comercial e Pix EMV."""

__version__ = "1.0.0"

from validabr.app import app, create_app

__all__ = ["__version__", "app", "create_app"]
