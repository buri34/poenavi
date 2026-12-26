import ssl
from urllib.error import HTTPError, URLError

import pytest

from src.poetore.exchange_tls import with_certificate_fallback


def _tls_error(code, message):
    error = ssl.SSLCertVerificationError(1, message)
    error.verify_code = code
    return URLError(error)


@pytest.mark.parametrize("error", [
    _tls_error(10, "certificate has expired"),
    _tls_error(20, "unable to get local issuer certificate"),
])
def test_fallback_retries_once_with_verification_enabled(error):
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        raise error

    with pytest.raises(URLError) as raised:
        with_certificate_fallback(fetch)

    assert raised.value is error
    assert len(calls) == 2
    assert calls[0] == {}
    context = calls[1]["context"]
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize("error", [
    _tls_error(9, "certificate is not yet valid"),
    _tls_error(18, "self-signed certificate"),
    _tls_error(23, "certificate revoked"),
    _tls_error(62, "hostname mismatch"),
    HTTPError("https://web.poecdn.com", 403, "Forbidden", {}, None),
    URLError("offline"),
])
def test_fallback_does_not_retry_other_errors(error):
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        raise error

    with pytest.raises(URLError) as raised:
        with_certificate_fallback(fetch)

    assert raised.value is error
    assert calls == [{}]
