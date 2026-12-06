import base64
import hashlib
import hmac
import os
import string

PBKDF2_ITERATIONS = int(os.getenv("CHACO_PBKDF2_ITERATIONS", "200000"))
SALT_BYTES = 16
HASH_NAME = "sha256"
PBKDF2_PREFIX = f"pbkdf2_{HASH_NAME}"


def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    derived = hashlib.pbkdf2_hmac(HASH_NAME, password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    derived_b64 = base64.b64encode(derived).decode("ascii")
    return f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${salt_b64}${derived_b64}"


def _is_legacy_sha256(value: str) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in string.hexdigits for ch in value)
    )


def verify_password(password: str, stored_hash: str) -> tuple[bool, bool]:
    if isinstance(stored_hash, str) and stored_hash.startswith(f"{PBKDF2_PREFIX}$"):
        parts = stored_hash.split("$", 3)
        if len(parts) != 4:
            return False, False
        _, iterations_raw, salt_b64, derived_b64 = parts
        try:
            iterations = int(iterations_raw)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(derived_b64)
        except (ValueError, TypeError):
            return False, False
        derived = hashlib.pbkdf2_hmac(HASH_NAME, password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(derived, expected), False

    if _is_legacy_sha256(stored_hash):
        legacy = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return hmac.compare_digest(legacy, stored_hash), True

    return False, False
