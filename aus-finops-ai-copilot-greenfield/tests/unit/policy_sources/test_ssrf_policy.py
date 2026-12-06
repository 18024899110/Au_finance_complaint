from __future__ import annotations

import ipaddress

import pytest

from packages.policy_sources.ssrf_policy import (
    PolicySourceAddressRejected,
    PolicySourceProxyRejected,
    PolicySourceUrlRejected,
    is_public_address,
    reject_proxy_configuration,
    require_public_resolution,
    validate_approved_target,
    validate_redirect_target,
)


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("100.64.0.1", False),
        ("169.254.1.1", False),
        ("192.168.1.1", False),
        ("192.0.2.1", False),
        ("198.18.0.1", False),
        ("203.0.113.1", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("fc00::1", False),
        ("fe80::1", False),
        ("2001:db8::1", False),
        ("2002:c0a8:0101::1", False),
        ("64:ff9b::c0a8:101", False),
        ("ff02::1", False),
    ],
)
def test_public_address_classification(address: str, expected: bool) -> None:
    assert is_public_address(address) is expected


def test_public_resolution_preserves_all_public_answers_for_provider_pinning() -> None:
    addresses = require_public_resolution(("8.8.8.8", ipaddress.ip_address("2606:4700:4700::1111")))

    assert addresses == (ipaddress.ip_address("8.8.8.8"), ipaddress.ip_address("2606:4700:4700::1111"))


@pytest.mark.parametrize(
    "answers",
    [
        (),
        ("127.0.0.1",),
        ("8.8.8.8", "10.0.0.8"),
        ("2606:4700:4700::1111", "fe80::1"),
        ("not-an-address",),
    ],
)
def test_resolution_rejects_empty_invalid_and_mixed_public_private_answers(
    answers: tuple[str, ...]
) -> None:
    with pytest.raises(PolicySourceAddressRejected):
        require_public_resolution(answers)


def test_approved_target_normalizes_default_https_port() -> None:
    target = validate_approved_target(
        url="https://POLICY.example.gov.au:443/complaints/current.pdf?view=public",
        approved_origin="https://policy.example.gov.au",
        approved_path_prefixes=("/complaints",),
    )

    assert target.url == "https://policy.example.gov.au/complaints/current.pdf?view=public"
    assert target.origin == "https://policy.example.gov.au"
    assert target.path == "/complaints/current.pdf"


@pytest.mark.parametrize(
    "url",
    [
        "http://policy.example.gov.au/complaints/current.pdf",
        "https://user:pass@policy.example.gov.au/complaints/current.pdf",
        "https://policy.example.gov.au/complaints/current.pdf#section",
        "https://127.0.0.1/complaints/current.pdf",
        "https://[::1]/complaints/current.pdf",
        "https://localhost/complaints/current.pdf",
        "https://policy.example.gov.au:444/complaints/current.pdf",
        "https://xn--p1ai.example.gov.au/complaints/current.pdf",
        "https://policy.example.gov.au/complaints/%252e%252e/admin.pdf",
        "https://policy.example.gov.au/complaints//admin.pdf",
    ],
)
def test_target_rejects_unsafe_url_forms(url: str) -> None:
    with pytest.raises(PolicySourceUrlRejected):
        validate_approved_target(
            url=url,
            approved_origin="https://policy.example.gov.au",
            approved_path_prefixes=("/complaints",),
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.gov.au/complaints/current.pdf",
        "https://policy.example.gov.au/other/current.pdf",
        "https://policy.example.gov.au/complaints-other/current.pdf",
    ],
)
def test_target_rejects_unapproved_origin_or_path(url: str) -> None:
    with pytest.raises(PolicySourceUrlRejected):
        validate_approved_target(
            url=url,
            approved_origin="https://policy.example.gov.au",
            approved_path_prefixes=("/complaints",),
        )


def test_relative_redirect_is_resolved_and_revalidated() -> None:
    current = validate_approved_target(
        url="https://policy.example.gov.au/complaints/2026/current.pdf",
        approved_origin="https://policy.example.gov.au",
        approved_path_prefixes=("/complaints",),
    )

    redirected = validate_redirect_target(
        location="../archive/previous.pdf",
        current_target=current,
        approved_origin="https://policy.example.gov.au",
        approved_path_prefixes=("/complaints",),
    )

    assert redirected.url == "https://policy.example.gov.au/complaints/archive/previous.pdf"


@pytest.mark.parametrize(
    "location",
    [
        "https://other.example.gov.au/complaints/current.pdf",
        "http://policy.example.gov.au/complaints/current.pdf",
        "/outside/current.pdf",
        "//other.example.gov.au/complaints/current.pdf",
        "https://policy.example.gov.au/complaints/%2e%2e/admin.pdf",
        " https://policy.example.gov.au/complaints/current.pdf",
    ],
)
def test_redirect_rejects_cross_origin_downgrade_and_path_escape(location: str) -> None:
    current = validate_approved_target(
        url="https://policy.example.gov.au/complaints/current.pdf",
        approved_origin="https://policy.example.gov.au",
        approved_path_prefixes=("/complaints",),
    )

    with pytest.raises(PolicySourceUrlRejected):
        validate_redirect_target(
            location=location,
            current_target=current,
            approved_origin="https://policy.example.gov.au",
            approved_path_prefixes=("/complaints",),
        )


def test_proxy_configuration_is_rejected_without_an_explicit_proxy_policy() -> None:
    with pytest.raises(PolicySourceProxyRejected):
        reject_proxy_configuration({"HTTPS_PROXY": "http://127.0.0.1:7892", "NO_PROXY": "localhost"})


def test_no_proxy_configuration_is_allowed() -> None:
    reject_proxy_configuration({"HTTPS_PROXY": "", "HTTP_PROXY": None, "NO_PROXY": "localhost"})
