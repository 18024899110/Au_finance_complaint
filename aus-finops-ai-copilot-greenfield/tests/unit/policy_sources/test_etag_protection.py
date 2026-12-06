from __future__ import annotations

from base64 import urlsafe_b64encode
from os import urandom

import pytest

from packages.policy_sources.etag_protection import (
    EtagProtectionError,
    FernetConditionalEtagProtector,
)


def _key() -> str:
    return urlsafe_b64encode(urandom(32)).decode("ascii")


def test_worker_protector_encrypts_etag_and_checks_its_integrity() -> None:
    protector = FernetConditionalEtagProtector(key=_key(), key_ref="official-sync-dev-v1")

    protected = protector.seal(etag='"upstream-etag-v1"')

    assert "upstream-etag" not in protected.ciphertext
    assert protector.open(protected=protected) == '"upstream-etag-v1"'


def test_worker_protector_rejects_the_wrong_key_or_tampered_fingerprint() -> None:
    protector = FernetConditionalEtagProtector(key=_key(), key_ref="official-sync-dev-v1")
    protected = protector.seal(etag='"upstream-etag-v1"')
    wrong_key = FernetConditionalEtagProtector(key=_key(), key_ref="official-sync-dev-v1")

    with pytest.raises(EtagProtectionError):
        wrong_key.open(protected=protected)
    with pytest.raises(EtagProtectionError):
        protector.open(protected=protected.model_copy(update={"fingerprint": "0" * 64}))
