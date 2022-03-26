import ipaddress

from django.conf import settings

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")
CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


class BlockedTargetError(ValueError):
    """Raised when a check target points to a private or restricted IP address."""


def allow_private_targets() -> bool:
    return bool(getattr(settings, "ALLOW_PRIVATE_TARGETS", False))


def is_ip_blocked(ip_str: str) -> bool:
    raw = (ip_str or "").strip()
    if "%" in raw:
        raw = raw.split("%", 1)[0]
    addr = ipaddress.ip_address(raw)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    ):
        return True

    if isinstance(addr, ipaddress.IPv4Address) and addr in CGNAT_NETWORK:
        return True

    return False


def validate_ip_address(ip_str: str, host: str = "") -> None:
    if allow_private_targets():
        return
    if is_ip_blocked(ip_str):
        raise BlockedTargetError(
            "This target resolves to a private or restricted network address."
        )


def validate_target_hostname(host: str) -> None:
    """Validate hostname or literal IP before saving a monitor."""
    if allow_private_targets():
        return
    normalized = (host or "").strip().lower().rstrip(".")
    if not normalized:
        return
    if normalized in BLOCKED_HOSTNAMES or normalized.endswith(BLOCKED_SUFFIXES):
        raise BlockedTargetError(
            "Monitoring local or private network addresses is disabled."
        )
    try:
        ipaddress.ip_address(normalized)
    except ValueError:
        return
    validate_ip_address(normalized, normalized)
