import secrets

from django_machine_auth.utils.settings import key_prefix

KEY_HINT_SECRET_CHARS = 4


def generate_api_key(prefix: str = None) -> str:
    effective_prefix = prefix or key_prefix()
    return f"{effective_prefix}{secrets.token_urlsafe(32)}"


def key_hint(raw_key: str, prefix: str = None) -> str:
    """Prefix plus a few random characters: enough to tell keys apart, far too little to guess one."""
    effective_prefix = prefix or key_prefix()
    if raw_key.startswith(effective_prefix):
        return raw_key[: len(effective_prefix) + KEY_HINT_SECRET_CHARS][:32]
    return raw_key[:KEY_HINT_SECRET_CHARS]
