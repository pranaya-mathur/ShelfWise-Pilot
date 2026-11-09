import base64
import hashlib
import logging
from cryptography.fernet import Fernet, InvalidToken
from app.core.config import settings

logger = logging.getLogger(__name__)


def _resolve_secret_material() -> str:
    """
    Prefer dedicated Shopify secret, then app SECRET_KEY.
    Never derive from AI_API_KEY (rotating AI keys must not orphan store tokens).
    Hardcoded material is only allowed in local development.
    """
    material = settings.SHOPIFY_CLIENT_SECRET or (
        settings.SECRET_KEY
        if settings.SECRET_KEY and "change-this" not in settings.SECRET_KEY
        else None
    )
    if material:
        return material

    if settings.ENVIRONMENT == "local":
        logger.warning(
            "Using local development Fernet material. Set SECRET_KEY or SHOPIFY_CLIENT_SECRET for pilot/prod."
        )
        return "shelfwise-local-dev-fernet-token-encryption-key"

    raise RuntimeError(
        "Cannot derive Shopify token encryption key. "
        "Set SECRET_KEY or SHOPIFY_CLIENT_SECRET before running outside local."
    )


_DERIVED_KEY = base64.urlsafe_b64encode(
    hashlib.sha256(_resolve_secret_material().encode()).digest()
)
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
    Outside local: fail closed on decrypt errors (do not treat ciphertext as a token).
    Local: allow legacy plaintext tokens used by older mock fixtures.
    """
    if not cipher_text:
        return ""
    try:
        decrypted_bytes = _CIPHER.decrypt(cipher_text.encode("utf-8"))
        return decrypted_bytes.decode("utf-8")
    except InvalidToken:
        looks_like_plaintext = (
            cipher_text.startswith("shpat_")
            or cipher_text.startswith("mock_")
            or cipher_text.startswith("pending_oauth_")
        )
        if settings.ENVIRONMENT == "local" and looks_like_plaintext:
            return cipher_text
        raise RuntimeError(
            "Failed to decrypt Shopify store credentials. Reconnect the store with a valid secret key."
        )
    except Exception as exc:
        raise RuntimeError(
            "Failed to decrypt Shopify store credentials. Reconnect the store."
        ) from exc
