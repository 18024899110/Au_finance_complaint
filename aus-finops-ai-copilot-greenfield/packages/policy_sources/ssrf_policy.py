"""Deterministic SSRF guards for approved official policy sources.

The HTTP provider owns DNS resolution and socket creation.  It must call these
functions immediately before every connection, then connect only to one of the
returned addresses.  Keeping the policy free of I/O makes the security rules
testable and prevents a caller from treating a URL string as an authorization.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import SplitResult, unquote, urljoin, urlsplit

type IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class PolicySourceAddressRejected(ValueError):
    """A DNS answer is not a publicly routable network address."""


class PolicySourceUrlRejected(ValueError):
    """A fetch or redirect URL is outside the approved source boundary."""


class PolicySourceProxyRejected(ValueError):
    """A provider was configured to use a proxy without explicit approval."""


@dataclass(frozen=True, slots=True)
class ApprovedFetchTarget:
    """A normalized HTTPS target proven to be within one allowlist version."""

    url: str
    origin: str
    host: str
    path: str


_FORBIDDEN_IPV4_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.31.196.0/24",
        "192.52.193.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "192.175.48.0/24",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
    )
)
_FORBIDDEN_IPV6_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "::/128",
        "::1/128",
        "::ffff:0:0/96",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "100::/64",
        "2001::/23",
        "2002::/16",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：判断目标是否满足状态条件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def is_public_address(value: str | IpAddress) -> bool:
    """Return whether *value* is a routable public IPv4 or IPv6 address.

    ``ipaddress.is_global`` is intentionally not the sole guard.  The explicit
    deny lists retain a conservative policy across Python classification-table
    changes and exclude address-translation ranges that could target private
    IPv4 networks.
    """

    address = _as_address(value)
    if not address.is_global:
        return False
    forbidden_networks = (
        _FORBIDDEN_IPV4_NETWORKS if isinstance(address, ipaddress.IPv4Address) else _FORBIDDEN_IPV6_NETWORKS
    )
    return not any(address in network for network in forbidden_networks)


# 1. 输入：调用方传入的 addresses。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[IpAddress, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def require_public_resolution(addresses: Iterable[str | IpAddress]) -> tuple[IpAddress, ...]:
    """Validate a complete DNS answer set and return addresses for pinning.

    Every answer must be public.  A mixed public/private answer is rejected
    rather than selecting the seemingly safe item, which closes DNS rebinding
    and dual-stack bypass opportunities.
    """

    resolved = tuple(_as_address(value) for value in addresses)
    if not resolved:
        raise PolicySourceAddressRejected("official_source_dns_no_answers")
    if any(not is_public_address(address) for address in resolved):
        raise PolicySourceAddressRejected("official_source_dns_non_public_address")
    return resolved


# 1. 输入：调用方传入的 url、approved_origin、approved_path_prefixes。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedFetchTarget；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def validate_approved_target(
    *,
    url: str,
    approved_origin: str,
    approved_path_prefixes: Iterable[str],
) -> ApprovedFetchTarget:
    """Normalize and verify an HTTPS URL against one approved origin/version."""

    origin = _normalize_origin(approved_origin)
    prefixes = tuple(_normalize_path_prefix(prefix) for prefix in approved_path_prefixes)
    if not prefixes:
        raise PolicySourceUrlRejected("official_source_path_prefix_required")

    parsed = _parse_https_url(url)
    path = parsed.path or "/"
    host = parsed.hostname
    if host is None:
        raise PolicySourceUrlRejected("official_source_host_invalid")
    target_origin = _origin_from_parts(host=host, port=parsed.port)
    if target_origin != origin:
        raise PolicySourceUrlRejected("official_source_origin_not_approved")
    if not _path_is_allowed(path, prefixes):
        raise PolicySourceUrlRejected("official_source_path_not_approved")

    normalized_url = f"{target_origin}{path}"
    if parsed.query:
        normalized_url = f"{normalized_url}?{parsed.query}"
    return ApprovedFetchTarget(
        url=normalized_url,
        origin=target_origin,
        host=host,
        path=path,
    )


# 1. 输入：调用方传入的 location、current_target、approved_origin、approved_path_prefixes。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedFetchTarget；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def validate_redirect_target(
    *,
    location: str,
    current_target: ApprovedFetchTarget,
    approved_origin: str,
    approved_path_prefixes: Iterable[str],
) -> ApprovedFetchTarget:
    """Resolve and validate one redirect without accepting a bare current URL.

    Redirects are allowed only if their fully resolved target remains within the
    approved origin and path prefixes.  The provider must still impose its
    redirect-count and loop limits.
    """

    if not location or location.strip() != location:
        raise PolicySourceUrlRejected("official_source_redirect_location_invalid")
    return validate_approved_target(
        url=urljoin(current_target.url, location),
        approved_origin=approved_origin,
        approved_path_prefixes=approved_path_prefixes,
    )


# 1. 输入：调用方传入的 proxies。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def reject_proxy_configuration(proxies: Mapping[str, str | None] | None) -> None:
    """Reject non-empty proxy settings supplied by a deployment or HTTP client.

    The provider must pass explicitly collected proxy settings here before it
    creates a client.  This function deliberately does not read environment
    variables; hidden ambient configuration must not become policy input.
    """

    if proxies is None:
        return
    proxy_values = (
        value
        for name, value in proxies.items()
        if name.lower() in {"http_proxy", "https_proxy", "all_proxy"}
    )
    if any(value is not None and value.strip() for value in proxy_values):
        raise PolicySourceProxyRejected("official_source_proxy_not_approved")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 IpAddress；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _as_address(value: str | IpAddress) -> IpAddress:
    try:
        return ipaddress.ip_address(value)
    except ValueError as error:
        raise PolicySourceAddressRejected("official_source_dns_invalid_address") from error


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _normalize_origin(value: str) -> str:
    parsed = _parse_https_url(value)
    if parsed.path not in {"", "/"} or parsed.query:
        raise PolicySourceUrlRejected("official_source_origin_must_not_include_path_or_query")
    return _origin_from_parts(host=parsed.hostname, port=parsed.port)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：解析受控输入为结构化结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SplitResult；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _parse_https_url(value: str) -> SplitResult:
    if not value or value.strip() != value:
        raise PolicySourceUrlRejected("official_source_url_invalid")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise PolicySourceUrlRejected("official_source_url_invalid") from error
    if (
        parsed.scheme.lower() != "https"
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.hostname
        or parsed.fragment
        or "\\" in parsed.netloc
    ):
        raise PolicySourceUrlRejected("official_source_url_invalid")
    host = _normalize_host(parsed.hostname)
    if host != parsed.hostname.lower():
        raise PolicySourceUrlRejected("official_source_url_invalid")
    if port not in {None, 443}:
        raise PolicySourceUrlRejected("official_source_port_not_approved")
    if parsed.path and (not parsed.path.startswith("/") or _unsafe_path(parsed.path)):
        raise PolicySourceUrlRejected("official_source_path_invalid")
    return parsed


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _normalize_host(value: str) -> str:
    host = value.rstrip(".").lower()
    if not host or len(host) > 253 or host == "localhost" or "." not in host:
        raise PolicySourceUrlRejected("official_source_host_invalid")
    try:
        host.encode("ascii")
        ipaddress.ip_address(host)
    except UnicodeEncodeError as error:
        raise PolicySourceUrlRejected("official_source_host_invalid") from error
    except ValueError:
        pass
    else:
        raise PolicySourceUrlRejected("official_source_ip_literal_not_allowed")
    labels = host.split(".")
    if any(
        not label
        or len(label) > 63
        or label.startswith("-")
        or label.endswith("-")
        or label.startswith("xn--")
        or not label.replace("-", "").isalnum()
        for label in labels
    ):
        raise PolicySourceUrlRejected("official_source_host_invalid")
    return host


# 1. 输入：调用方传入的 host、port。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _origin_from_parts(*, host: str | None, port: int | None) -> str:
    if host is None:
        raise PolicySourceUrlRejected("official_source_host_invalid")
    normalized_host = _normalize_host(host)
    if port not in {None, 443}:
        raise PolicySourceUrlRejected("official_source_port_not_approved")
    return f"https://{normalized_host}"


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _normalize_path_prefix(value: str) -> str:
    if not value.startswith("/") or "?" in value or "#" in value or _unsafe_path(value):
        raise PolicySourceUrlRejected("official_source_path_prefix_invalid")
    return "/" if value == "/" else value.rstrip("/")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _unsafe_path(value: str) -> bool:
    decoded = value
    try:
        for _ in range(4):
            next_value = _percent_decode(decoded)
            if next_value == decoded:
                break
            decoded = next_value
    except UnicodeDecodeError:
        return True
    return (
        "\\" in decoded
        or "//" in decoded
        or any(character.isspace() or ord(character) < 32 for character in decoded)
        or any(part in {".", ".."} for part in decoded.split("/"))
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _percent_decode(value: str) -> str:
    return unquote(value, encoding="utf-8", errors="strict")


# 1. 输入：调用方传入的 path、prefixes。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _path_is_allowed(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(prefix == "/" or path == prefix or path.startswith(f"{prefix}/") for prefix in prefixes)
