"""Database connection from .env (or real environment variables, which win)."""

import os
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key, value)


def connect():
    load_env()
    return psycopg.connect()  # libpq reads the PG* variables
