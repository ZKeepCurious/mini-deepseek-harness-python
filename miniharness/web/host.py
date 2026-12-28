"""监听地址分类（对齐上游 webserver host 谓词）。"""
from __future__ import annotations

import ipaddress

__all__ = ["is_loopback_host", "is_wildcard_host"]


def _parse_host(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    host = value.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return ipaddress.ip_address(host)


def is_wildcard_host(value: str) -> bool:
    """host 是否为通配监听地址（0.0.0.0 / :: / IPv4-mapped 0.0.0.0）。"""
    lowered = value.strip().lower()
    if lowered in ("0.0.0.0", "::", "::ffff:0.0.0.0"):
        return True
    try:
        addr = _parse_host(value)
        if addr.is_unspecified:
            return True
        if isinstance(addr, ipaddress.IPv6Address):
            mapped = addr.ipv4_mapped
            if mapped is not None and mapped.is_unspecified:
                return True
        return False
    except ValueError:
        return False


def is_loopback_host(value: str) -> bool:
    """host 是否为回环地址（含 IPv4-mapped ::ffff:127.0.0.1）。"""
    try:
        return _parse_host(value).is_loopback
    except ValueError:
        return value.strip().lower() in ("localhost", "127.0.0.1", "::1")