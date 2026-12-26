"""Certificate verification fallback shared by the GGG exchange clients."""

from __future__ import annotations

import ssl
from collections.abc import Callable
from typing import TypeVar
from urllib.error import HTTPError, URLError

import certifi

_T = TypeVar("_T")
_FALLBACK_REASONS = frozenset({"tls_certificate_expired", "tls_untrusted_issuer"})


def classify_tls_failure(exc: BaseException) -> str:
    """Return a stable, privacy-safe TLS reason without exposing raw details."""
    verify_code = getattr(exc, "verify_code", None)
    verify_message = getattr(exc, "verify_message", None)
    text = " ".join(
        str(value).casefold()
        for value in (verify_message, exc)
        if value
    )

    if verify_code == 9 or "not yet valid" in text:
        return "tls_certificate_not_yet_valid"
    if verify_code == 10 or "certificate has expired" in text:
        return "tls_certificate_expired"
    if verify_code in {18, 19} or "self-signed" in text or "self signed" in text:
        return "tls_self_signed"
    if verify_code in {62, 63, 64} or any(fragment in text for fragment in (
        "hostname mismatch",
        "doesn't match",
        "does not match",
        "not valid for",
    )):
        return "tls_hostname_mismatch"
    if verify_code == 23 or "certificate revoked" in text:
        return "tls_certificate_revoked"
    if verify_code in {2, 20, 21, 24, 27} or any(fragment in text for fragment in (
        "unable to get issuer certificate",
        "unable to get local issuer certificate",
        "unable to verify the first certificate",
        "unable to verify leaf signature",
        "unknown ca",
    )):
        return "tls_untrusted_issuer"
    if isinstance(exc, (ssl.SSLCertVerificationError, ssl.CertificateError)):
        return "tls_certificate"
    if "certificate verify failed" in text:
        return "tls_certificate"
    return "tls_handshake"


def with_certificate_fallback(fetch: Callable[..., _T]) -> _T:
    """Retry once with certifi for an expired certificate or untrusted issuer."""
    try:
        return fetch()
    except (URLError, ssl.SSLError) as error:
        reason = error
        while isinstance(reason, URLError) and not isinstance(reason, HTTPError):
            reason = reason.reason
        if not isinstance(reason, ssl.SSLError):
            raise
        if classify_tls_failure(reason) not in _FALLBACK_REASONS:
            raise
        return fetch(context=ssl.create_default_context(cafile=certifi.where()))
