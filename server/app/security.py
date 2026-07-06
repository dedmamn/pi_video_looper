import hashlib
import secrets

from fastapi import Header, HTTPException

from .config import ADMIN_API_KEY


def generate_token() -> str:
    return secrets.token_hex(32)


def generate_pairing_id() -> str:
    return secrets.token_urlsafe(16)


def generate_pairing_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def verify_admin_key(x_admin_key: str = Header(...)):
    if not secrets.compare_digest(x_admin_key, ADMIN_API_KEY):
        raise HTTPException(status_code=401, detail='invalid admin key')
