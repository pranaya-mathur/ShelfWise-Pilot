import base64
import hashlib
from typing import Optional
from cryptography.fernet import Fernet
from app.core.config import settings

# Derive a consistent 32-byte url-safe base64 key from project secret/name
_SECRET_MATERIAL = (
    getattr(settings, "SHOPIFY_CLIENT_SECRET", None)
    or getattr(settings, "AI_API_KEY", None)
    or "shelfwise-secure-fernet-token-encryption-key-2026"
)
_DERIVED_KEY = base64.urlsafe_b64encode(hashlib.sha256(_SECRET_MATERIAL.encode()).digest())
_CIPHER = Fernet(_DERIVED_KEY)


def encrypt_token(raw_token: str) -> str:
    """
    Encrypts a Shopify access token at rest using AES-128-CBC + HMAC-SHA256 (Fernet).
    """
    if not raw_token:
        return ""
    encrypted_bytes = _CIPHER.encrypt(raw_token.encode("utf-8"))
    return encrypted_bytes.decode("utf-8")


def decrypt_token(cipher_text: str) -> str:
    """
    Decrypts an encrypted Shopify access token for API authorization.
    """
    if not cipher_text:
        return ""
    try:
        decrypted_bytes = _CIPHER.decrypt(cipher_text.encode("utf-8"))
        return decrypted_bytes.decode("utf-8")
    except Exception:
        # Fallback if raw token was stored in mock/local mode
        return cipher_text

