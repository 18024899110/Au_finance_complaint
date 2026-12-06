from packages.privacy.australian_identifiers import AustralianIdentifierRecognizer
from packages.schemas.experience import PrivacyRiskLevel


def test_identifier_recognizer_emits_fingerprint_without_original_value() -> None:
    text = "Contact jane@example.com or call 0412 345 678."
    findings = AustralianIdentifierRecognizer(fingerprint_key=b"k" * 32).detect(
        text=text, location_prefix="facts.0"
    )
    assert {finding.category for finding in findings} >= {"email", "phone"}
    assert all(finding.value_fingerprint != text for finding in findings)
    assert any(finding.severity is PrivacyRiskLevel.HIGH for finding in findings)


def test_critical_identifier_is_hard_blocked() -> None:
    findings = AustralianIdentifierRecognizer(fingerprint_key=b"k" * 32).detect(
        text="TFN 123 456 789", location_prefix="facts.0"
    )
    assert any(finding.category == "tfn" and finding.hard_block for finding in findings)
