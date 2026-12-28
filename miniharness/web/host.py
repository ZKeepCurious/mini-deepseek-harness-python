"""监听地址分类（对齐上游 webserver host 谓词）。"""
from __future__ import annotations

import ipaddress
import re

__all__ = ["is_loopback_host", "is_wildcard_host"]

# 对齐 upstream index.ts `IPV4_TAIL` / `withHexTail`。
_IPV4_TAIL = re.compile(r"^(.*:)(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")


def _with_hex_tail(host: str) -> str:
    match = _IPV4_TAIL.match(host)
    if match is None:
        return host
    head = match.group(1)
    octets = (int(match.group(2)), int(match.group(3)), int(match.group(4)), int(match.group(5)))
    high = (octets[0] << 8) | octets[1]
    low = (octets[2] << 8) | octets[3]
    return f"{head}{high:x}:{low:x}"


def _parse_host(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    host = value.strip()
    # 对齐 node:net `isIP`：带方括号的文本不是可 listen 的字面量。
    if "[" in host or "]" in host:
        raise ValueError("not a concrete IP literal")
    zone_at = host.find("%")
    if zone_at != -1:
        host = host[:zone_at]
    host = _with_hex_tail(host)
    parsed = ipaddress.ip_address(host)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def _is_wildcard_address(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv4Address):
        return int(addr) == 0
    return addr.packed == b"\x00" * 16


def is_wildcard_host(value: str) -> bool:
    """host 是否为通配监听地址（任意接口 / IPv4-mapped 形式的 IPv4 any）。"""
    try:
        return _is_wildcard_address(_parse_host(value))
    except ValueError:
        return False


def is_loopback_host(value: str) -> bool:
    """host 是否为回环地址（含 IPv4-mapped 与 `::0.0.0.1` 混写形式）。"""
    try:
        return _parse_host(value).is_loopback
    except ValueError:
        return value.strip().lower() in ("localhost", "127.0.0.1", "::1")