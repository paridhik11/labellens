"""Central config. Read secrets from environment, never hard-code."""
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

try:
    from dotenv import load_dotenv
except ImportError:  # optional in tests
    def load_dotenv(*_a, **_k):
        return False

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://labellens:labellens@localhost:5432/labellens")
OPENFDA_API_KEY = os.getenv("OPENFDA_API_KEY", "")
SEED = 42


def workflow_account(role: str) -> tuple[str, str]:
    """Read optional local workflow-test credentials from the environment, never source-code defaults."""
    if role not in ("editor", "reviewer"):
        raise ValueError("Workflow credentials support editor and reviewer accounts")
    prefix = f"LABELLENS_{role.upper()}"
    return os.getenv(prefix + "_USER", ""), os.getenv(prefix + "_PASSWORD", "")


@dataclass(frozen=True)
class AuthSettings:
    """Authentication defaults; insecure identity headers require explicit local demo mode."""

    mode: str
    origin: str
    cookie_secure: bool
    session_seconds: int = 8 * 60 * 60

    @classmethod
    def from_env(cls) -> "AuthSettings":
        """Read deployment settings and refuse invalid modes or nonlocal plaintext sessions."""
        mode = os.getenv("LABELLENS_AUTH_MODE", "secure")
        if mode not in ("secure", "demo"):
            raise ValueError("LABELLENS_AUTH_MODE must be secure or demo")
        origin = os.getenv("LABELLENS_PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        parsed = urlsplit(origin)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path:
            raise ValueError("LABELLENS_PUBLIC_BASE_URL must be an HTTP(S) origin without a path")
        local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        secure = os.getenv("LABELLENS_COOKIE_SECURE", "1" if parsed.scheme == "https" else "0") == "1"
        if mode == "secure" and not local and (parsed.scheme != "https" or not secure):
            raise ValueError("Nonlocal secure authentication requires HTTPS and secure cookies")
        return cls(mode, origin, secure)
