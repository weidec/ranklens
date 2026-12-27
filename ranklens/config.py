"""Runtime configuration.

The defaults are deliberately conservative.  The private-network override is a
test-only switch and is never exposed in the web UI.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    """All tunable limits in one place.  Defaults never allow private fetches."""

    host: str = "127.0.0.1"
    port: int = 8765
    fetch_timeout: float = 8.0
    max_fetch_bytes: int = 1_500_000
    max_redirects: int = 5
    max_request_bytes: int = 1_200_000
    max_raw_html_bytes: int = 1_000_000
    max_keywords: int = 12
    max_keyword_length: int = 60
    max_url_length: int = 2048
    # Only for automated tests with local fixture servers.  Never enable this
    # for an instance that accepts URLs from untrusted users.
    allow_private_network_for_tests: bool = False
    demo_keywords: tuple[str, ...] = ("B2B 内容营销", "内容营销策略", "线索转化")

    @classmethod
    def from_env(cls) -> "Config":
        defaults = cls()
        return cls(
            port=_env_int("RANKLENS_PORT", defaults.port, 1, 65535),
            fetch_timeout=_env_float("RANKLENS_FETCH_TIMEOUT", defaults.fetch_timeout, 0.2, 60.0),
            max_fetch_bytes=_env_int(
                "RANKLENS_MAX_FETCH_BYTES", defaults.max_fetch_bytes, 1024, 5_000_000
            ),
            max_redirects=_env_int(
                "RANKLENS_MAX_REDIRECTS", defaults.max_redirects, 0, 20
            ),
            max_request_bytes=_env_int(
                "RANKLENS_MAX_REQUEST_BYTES", defaults.max_request_bytes, 4096, 10_000_000
            ),
            max_raw_html_bytes=_env_int(
                "RANKLENS_MAX_RAW_HTML_BYTES", defaults.max_raw_html_bytes, 1024, 5_000_000
            ),
            allow_private_network_for_tests=_env_flag(
                "RANKLENS_TEST_ALLOW_PRIVATE_NETWORK"
            ),
        )

    def public_dict(self) -> dict:
        """Safe subset for /api/health — never leaks test-only switches."""

        return {
            "host": self.host,
            "port": self.port,
            "fetch_timeout": self.fetch_timeout,
            "max_fetch_bytes": self.max_fetch_bytes,
            "max_redirects": self.max_redirects,
            "max_raw_html_bytes": self.max_raw_html_bytes,
            "max_keywords": self.max_keywords,
        }
