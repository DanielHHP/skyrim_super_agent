from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.connectors.errors import ConnectorServiceError


@dataclass(frozen=True)
class ResolvedTarget:
    url: str
    hostname: str
    port: int
    ip_addresses: tuple[str, ...]

    @property
    def ip_address(self) -> str:
        return self.ip_addresses[0]


def _entries(value: str) -> set[tuple[str, int | None]]:
    result: set[tuple[str, int | None]] = set()
    for raw in value.split(","):
        item = raw.strip().lower()
        if not item:
            continue
        host = item
        port: int | None = None
        if item.startswith("["):
            end = item.find("]")
            if end < 0:
                continue
            host = item[1:end]
            suffix = item[end + 1 :]
            if suffix.startswith(":") and suffix[1:].isdigit():
                port = int(suffix[1:])
        elif item.count(":") == 1:
            candidate_host, candidate_port = item.rsplit(":", 1)
            if candidate_port.isdigit():
                host = candidate_host
                port = int(candidate_port)
        result.add((host, port))
    return result


def _exact_match(
    entries: set[tuple[str, int | None]],
    hostname: str,
    port: int,
) -> bool:
    return (hostname.lower(), port) in entries or (
        hostname.lower(),
        None,
    ) in entries


class ConnectorAddressPolicy:
    """Resolve once, validate every address, then pin the selected address."""

    def __init__(
        self,
        *,
        allowed_hosts: str,
        test_allowed_hosts: str,
        allow_loopback_http: bool,
    ) -> None:
        self._allowed = _entries(allowed_hosts)
        self._test_allowed = _entries(test_allowed_hosts)
        self._allow_loopback_http = allow_loopback_http

    def resolve(self, endpoint: str) -> ResolvedTarget:
        normalized = endpoint.strip()
        if not normalized or len(normalized) > 2048:
            raise ConnectorServiceError(
                422, "INVALID_ENDPOINT", "connector endpoint is invalid"
            )
        if "\x00" in normalized or "#" in normalized:
            raise ConnectorServiceError(
                422, "INVALID_ENDPOINT", "connector endpoint is invalid"
            )
        parsed = urlsplit(normalized)
        if parsed.scheme not in {"http", "https"}:
            raise ConnectorServiceError(
                422,
                "INVALID_ENDPOINT_SCHEME",
                "connector endpoint must use HTTP or HTTPS",
            )
        if (
            parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or not parsed.hostname
        ):
            raise ConnectorServiceError(
                422,
                "UNSAFE_ENDPOINT",
                "connector endpoint must not contain credentials, a query or a fragment",
            )
        try:
            hostname = parsed.hostname.rstrip(".").lower()
            ascii_host = hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise ConnectorServiceError(
                422, "INVALID_ENDPOINT_HOST", "connector host is invalid"
            ) from exc
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port < 1 or port > 65535:
            raise ConnectorServiceError(
                422, "INVALID_ENDPOINT_PORT", "connector port is invalid"
            )

        test_match = _exact_match(self._test_allowed, ascii_host, port)
        allowed_match = _exact_match(self._allowed, ascii_host, port)
        if parsed.scheme == "http" and not (
            test_match and self._allow_loopback_http
        ):
            raise ConnectorServiceError(
                422,
                "HTTPS_REQUIRED",
                "connector endpoint must use HTTPS unless it is an explicitly approved loopback test",
            )

        try:
            infos = socket.getaddrinfo(
                ascii_host,
                port,
                type=socket.SOCK_STREAM,
                proto=socket.IPPROTO_TCP,
            )
        except socket.gaierror as exc:
            raise ConnectorServiceError(
                422,
                "ENDPOINT_HOST_UNRESOLVED",
                "connector host could not be resolved",
            ) from exc
        addresses = sorted({item[4][0] for item in infos})
        if not addresses:
            raise ConnectorServiceError(
                422,
                "ENDPOINT_HOST_UNRESOLVED",
                "connector host could not be resolved",
            )

        for raw_address in addresses:
            try:
                address = ipaddress.ip_address(
                    raw_address.split("%", 1)[0]
                )
            except ValueError as exc:
                raise ConnectorServiceError(
                    422,
                    "ENDPOINT_ADDRESS_INVALID",
                    "connector host resolved to an invalid address",
                ) from exc
            metadata_ip = (
                str(address) in {"169.254.169.254", "100.100.100.200"}
                or str(address) == "fd00:ec2::254"
                or (
                    isinstance(address, ipaddress.IPv6Address)
                    and address.ipv4_mapped is not None
                    and str(address.ipv4_mapped) == "169.254.169.254"
                )
            )
            if metadata_ip:
                raise ConnectorServiceError(
                    422,
                    "ENDPOINT_METADATA_DENIED",
                    "connector host resolves to a cloud metadata address",
                )
            if allowed_match or test_match:
                continue
            if not address.is_global:
                raise ConnectorServiceError(
                    422,
                    "ENDPOINT_NETWORK_DENIED",
                    "connector host resolves to a non-public address",
                )

        return ResolvedTarget(
            url=normalized,
            hostname=ascii_host,
            port=port,
            ip_addresses=tuple(
                address.split("%", 1)[0] for address in addresses
            ),
        )
