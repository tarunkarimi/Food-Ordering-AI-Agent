"""Database URL normalization for the backend's PostgreSQL driver."""

import base64
import binascii
import hashlib
from pathlib import Path
import re
from urllib.parse import unquote

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


_SUPABASE_HOST_SUFFIXES = (".supabase.com", ".supabase.co")
_SUPABASE_CA_CERT_PATH = (
    Path(__file__).resolve().parents[2]
    / "certs"
    / "supabase-root-ca-2021.crt"
)
_SUPABASE_CA_SHA256 = "807025AD50D4ED219D2C9C7D299C004F824EB00CF7F65AFEF607D07B72E6CAFA"
_PEM_CERTIFICATE = re.compile(
    rb"-----BEGIN CERTIFICATE-----\s*(.*?)\s*-----END CERTIFICATE-----",
    re.DOTALL,
)


def _parse_database_url(url: str) -> URL:
    """Parse normal URLs, repairing legacy unescaped reserved userinfo safely.

    PostgreSQL URLs should percent-encode reserved characters in usernames and
    passwords. For existing local configuration that contains raw reserved
    characters, split userinfo from the endpoint at the final ``@`` and rebuild
    a structured SQLAlchemy URL. Credentials are decoded once, then URL.create
    performs the corresponding safe encoding during rendering.
    """
    if not isinstance(url, str) or not url:
        raise ValueError("Database URL is invalid.")

    try:
        parsed = make_url(url)
    except (ArgumentError, TypeError, ValueError):
        parsed = None

    if parsed is not None and "@" not in (parsed.host or ""):
        if not parsed.host:
            raise ValueError("Database URL is invalid.") from None
        return parsed

    scheme, separator, remainder = url.partition("://")
    userinfo, at_separator, endpoint = remainder.rpartition("@")
    if not separator or not at_separator or not scheme or not endpoint:
        raise ValueError("Database URL is invalid.") from None

    username, colon, password = userinfo.partition(":")
    if not username:
        raise ValueError("Database URL is invalid.") from None

    try:
        endpoint_url = make_url(f"{scheme}://foodai-url-parser@{endpoint}")
    except (ArgumentError, TypeError, ValueError):
        raise ValueError("Database URL is invalid.") from None

    if not endpoint_url.host or "@" in endpoint_url.host:
        raise ValueError("Database URL is invalid.") from None

    try:
        return URL.create(
            drivername=scheme,
            username=unquote(username),
            password=unquote(password) if colon else None,
            host=endpoint_url.host,
            port=endpoint_url.port,
            database=endpoint_url.database,
            query=dict(endpoint_url.query),
        )
    except (ArgumentError, TypeError, ValueError):
        raise ValueError("Database URL is invalid.") from None


def _validate_supabase_ca_certificate(
    certificate_path: Path = _SUPABASE_CA_CERT_PATH,
) -> Path:
    """Require the verified, public Supabase Root 2021 CA certificate."""
    try:
        certificate_data = certificate_path.read_bytes()
    except OSError:
        raise RuntimeError(
            "The Supabase root CA certificate is missing or unreadable."
        ) from None

    certificates = _PEM_CERTIFICATE.findall(certificate_data)
    if len(certificates) != 1:
        raise RuntimeError(
            "The Supabase root CA certificate file is invalid."
        )

    try:
        encoded_certificate = re.sub(rb"\s+", b"", certificates[0])
        certificate_der = base64.b64decode(encoded_certificate, validate=True)
    except (binascii.Error, ValueError):
        raise RuntimeError(
            "The Supabase root CA certificate file is invalid."
        ) from None

    fingerprint = hashlib.sha256(certificate_der).hexdigest().upper()
    if fingerprint != _SUPABASE_CA_SHA256:
        raise RuntimeError(
            "The Supabase root CA certificate does not match the verified certificate."
        )

    return certificate_path.resolve()


def normalize_database_url(url: str) -> str:
    """Select psycopg and strictly verify TLS for hosted Supabase URLs."""
    parsed = _parse_database_url(url)
    if parsed.drivername in {"postgres", "postgresql"}:
        parsed = parsed.set(drivername="postgresql+psycopg")

    host = (parsed.host or "").casefold()
    if host.endswith(_SUPABASE_HOST_SUFFIXES):
        certificate_path = _validate_supabase_ca_certificate()
        parsed = parsed.update_query_dict(
            {
                "sslmode": "verify-full",
                "sslrootcert": str(certificate_path),
            }
        )

    return parsed.render_as_string(hide_password=False)
