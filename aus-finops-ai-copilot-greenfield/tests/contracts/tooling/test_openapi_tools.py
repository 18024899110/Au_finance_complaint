from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI

from scripts.check_openapi_breaking import _approved_breaks, find_breaking_changes
from scripts.export_openapi import export_openapi


def _operation(*, request: dict[str, object], response: dict[str, object]) -> dict[str, object]:
    return {
        "requestBody": {"content": {"application/json": {"schema": request}}},
        "responses": {"200": {"content": {"application/json": {"schema": response}}}},
    }


def _schema(properties: dict[str, object], required: list[str]) -> dict[str, object]:
    return {"type": "object", "properties": properties, "required": required}


def test_export_is_deterministic_canonical_json(tmp_path: Path) -> None:
    app = FastAPI()

    @app.post("/widgets")
    async def create_widget() -> dict[str, str]:
        return {"status": "ok"}

    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    export_openapi(app=app, output=first)
    export_openapi(app=app, output=second)

    assert first.read_bytes() == second.read_bytes()
    assert list(json.loads(first.read_text(encoding="utf-8"))) == sorted(
        json.loads(first.read_text(encoding="utf-8"))
    )


def test_reports_removed_path() -> None:
    baseline = {"paths": {"/widgets": {"post": _operation(request={}, response={})}}}
    candidate = {"paths": {}}

    changes = find_breaking_changes(baseline=baseline, candidate=candidate)

    assert "removed path: /widgets" in changes


def test_reports_removed_method() -> None:
    baseline = {"paths": {"/widgets": {"post": _operation(request={}, response={})}}}
    candidate = {"paths": {"/widgets": {}}}

    changes = find_breaking_changes(baseline=baseline, candidate=candidate)

    assert "removed method: POST /widgets" in changes


def test_reports_removed_request_and_response_fields() -> None:
    baseline = {
        "paths": {
            "/widgets": {
                "post": _operation(
                    request=_schema({"id": {"type": "string"}, "note": {"type": "string"}}, ["id"]),
                    response=_schema({"id": {"type": "string"}, "state": {"type": "string"}}, ["id", "state"]),
                )
            }
        }
    }
    candidate = {
        "paths": {
            "/widgets": {
                "post": _operation(
                    request=_schema({"id": {"type": "string"}}, ["id"]),
                    response=_schema({"id": {"type": "string"}}, ["id"]),
                )
            }
        }
    }

    changes = find_breaking_changes(baseline=baseline, candidate=candidate)

    assert "removed request field: POST /widgets application/json note" in changes
    assert "removed response field: POST /widgets 200 application/json state" in changes


def test_reports_request_and_response_requiredness_breaks() -> None:
    baseline = {
        "paths": {
            "/widgets": {
                "post": _operation(
                    request=_schema({"note": {"type": "string"}}, []),
                    response=_schema({"state": {"type": "string"}}, ["state"]),
                )
            }
        }
    }
    candidate = {
        "paths": {
            "/widgets": {
                "post": _operation(
                    request=_schema({"note": {"type": "string"}}, ["note"]),
                    response=_schema({"state": {"type": "string"}}, []),
                )
            }
        }
    }

    changes = find_breaking_changes(baseline=baseline, candidate=candidate)

    assert "request field became required: POST /widgets application/json note" in changes
    assert "response field became optional: POST /widgets 200 application/json state" in changes


def test_allowlist_requires_an_explicit_string_array(tmp_path: Path) -> None:
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text('{"approved_breaks": ["removed path: /legacy"]}', encoding="utf-8")
    assert _approved_breaks(allowlist) == frozenset({"removed path: /legacy"})

    allowlist.write_text('{"approved_breaks": [1]}', encoding="utf-8")
    with pytest.raises(ValueError, match="string array"):
        _approved_breaks(allowlist)
