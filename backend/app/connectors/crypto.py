from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.connectors.errors import ConnectorServiceError


class ConnectorCredentialCipher:
    def __init__(self, raw_key: str, key_version: str) -> None:
        self._key_version = key_version.strip()
        self._fernet: Fernet | None = None
        if not raw_key.strip():
            return
        try:
            self._fernet = Fernet(raw_key.strip().encode("ascii"))
        except (ValueError, TypeError):
            self._fernet = None

    @property
    def available(self) -> bool:
        return self._fernet is not None and bool(self._key_version)

    @property
    def key_version(self) -> str:
        return self._key_version

    def encrypt(self, plaintext: str) -> str:
        fernet = self._require_cipher()
        encrypted = fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{self._key_version}:{encrypted}"

    def decrypt(self, ciphertext: str, key_version: str | None) -> str:
        fernet = self._require_cipher()
        if key_version != self._key_version:
            raise ConnectorServiceError(
                503,
                "CONNECTOR_CREDENTIAL_KEY_MISMATCH",
                "stored connector credential uses another encryption key",
            )
        prefix = f"{self._key_version}:"
        if not ciphertext.startswith(prefix):
            raise ConnectorServiceError(
                503,
                "CONNECTOR_CREDENTIAL_CORRUPT",
                "stored connector credential is invalid",
            )
        try:
            return fernet.decrypt(
                ciphertext[len(prefix) :].encode("ascii")
            ).decode("utf-8")
        except (InvalidToken, UnicodeError, ValueError) as exc:
            raise ConnectorServiceError(
                503,
                "CONNECTOR_CREDENTIAL_DECRYPT_FAILED",
                "stored connector credential could not be decrypted",
            ) from exc

    def _require_cipher(self) -> Fernet:
        if self._fernet is None or not self._key_version:
            raise ConnectorServiceError(
                503,
                "CONNECTOR_CREDENTIAL_KEY_UNAVAILABLE",
                "connector credential encryption is not configured",
            )
        return self._fernet
