"""Collect value-free evidence for a single authorized financial test query."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tomllib
from collections import Counter
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field, SecretStr, ValidationError

from financial_budget_mcp.config import ApiOrigin, ConfigError, read_private_file, read_token_file
from financial_budget_mcp.models import BUDGET_ROUTE, BudgetInterface, FilterId, FilterText, StrictModel

MAX_RESPONSE_BYTES = 512 * 1024
_MISSING = object()
_DOCUMENTED_VALUES = frozenset({"true", "false", "0", "200"})


class ProbeConfig(StrictModel):
    api_origin: ApiOrigin = Field(repr=False)
    access_token_file: str = Field(repr=False)
    operator: FilterId = Field(repr=False)
    corp_name: FilterText = Field(repr=False)
    interface: BudgetInterface
    datajson_encoding: Literal["json-object", "json-string", "form"]
    pagination_encoding: Literal["string", "number"] = "string"
    page_no: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=1, ge=1, le=10)


class ProbeError(ValueError):
    """A diagnostic code suitable for display without request context."""


async def inspect_query(
    config: ProbeConfig, access_token: SecretStr, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, object]:
    """Send one bounded POST and report only known response locations, types and counts."""
    unit_field = "corp_name"
    page = {"pageNo": config.page_no, "pageSize": config.page_size}
    data = {
        "header": {"operator": config.operator},
        "mainTable": {unit_field: config.corp_name},
        "pageInfo": {key: str(value) for key, value in page.items()} if config.pagination_encoding == "string" else page,
    }
    encoded = data if config.datajson_encoding == "json-object" else json.dumps(data, separators=(",", ":"))
    body = {"datajson": encoded}
    request_body = {"data": body} if config.datajson_encoding == "form" else {"json": body}
    headers = {"accessToken": access_token.get_secret_value(), "Accept": "application/json", "Accept-Encoding": "identity"}
    url = f"{config.api_origin}{BUDGET_ROUTE}/{config.interface}"
    content = bytearray()
    try:
        async with (
            asyncio.timeout(20),
            httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), trust_env=False, transport=transport) as client,
            client.stream("POST", url, headers=headers, follow_redirects=False, **request_body) as response,
        ):
            status = response.status_code
            if response.headers.get("content-encoding", "").strip().lower() not in {"", "identity"}:
                raise ProbeError("UNSUPPORTED_CONTENT_ENCODING")
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ProbeError("RESPONSE_TOO_LARGE")
                content.extend(chunk)
    except (TimeoutError, httpx.TimeoutException):
        raise ProbeError("UPSTREAM_TIMEOUT") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ProbeError("UPSTREAM_REQUEST_FAILED") from None

    report: dict[str, object] = {
        "interface": config.interface,
        "datajson_encoding": config.datajson_encoding,
        "pagination_encoding": config.pagination_encoding,
        "page_no": config.page_no,
        "page_size": config.page_size,
        "http_status": status,
        "response_bytes": len(content),
    }
    if not content:
        report["body_kind"] = "empty"
        return report
    try:
        payload = json.loads(content, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError):
        report["body_kind"] = "invalid_json"
        return report
    report["body_kind"] = _kind(payload)
    if isinstance(payload, dict):
        report["message_code"] = _status(_member(_member(payload, "message"), "code"))
        report["envelopes"] = {
            "datajson": _describe_envelope(_member(payload, "datajson"), unit_field, config.corp_name),
            "data.datajson": _describe_envelope(_member(_member(payload, "data"), "datajson"), unit_field, config.corp_name),
        }
    return report


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_json_constant(_: str) -> None:
    raise ValueError("invalid JSON constant")


def _member(value: object, key: str) -> object:
    return value.get(key, _MISSING) if isinstance(value, dict) else _MISSING


def _kind(value: object) -> str:
    if value is _MISSING:
        return "missing"
    if value is None:
        return "null"
    return {dict: "object", list: "array", str: "string", bool: "boolean", int: "number", float: "number"}[type(value)]


def _status(value: object) -> dict[str, str]:
    status = {"kind": _kind(value)}
    if type(value) in {bool, str, int}:
        candidate = str(value).lower()
        if candidate in _DOCUMENTED_VALUES:
            status["documented_value"] = candidate
    return status


def _describe_envelope(envelope: object, unit_field: str, corp_name: str) -> dict[str, object]:
    report: dict[str, object] = {"kind": _kind(envelope)}
    if not isinstance(envelope, dict):
        return report
    records = _member(envelope, "datas")
    report["datas_kind"] = _kind(records)
    report["status"] = _status(_member(envelope, "status"))
    report["pagination"] = {key: _kind(_member(envelope, key)) for key in ("pageInfo", "total", "totalCount", "hasMore")}
    page_info = _member(envelope, "pageInfo")
    if isinstance(page_info, dict):
        report["page_info_fields"] = {
            key: _kind(_member(page_info, key)) for key in ("pageNo", "pageSize", "total", "totalCount", "hasMore")
        }
    if not isinstance(records, list):
        return report
    report["records"] = len(records)
    report["record_types"] = dict(Counter(_kind(record) for record in records))
    report["nodes"] = {
        node: dict(Counter(_kind(_member(record, node)) for record in records)) for node in ("mainTable", "detail1", "detail2", "detail3")
    }
    unit = dict.fromkeys(("scalar_match", "wrapped_match", "mismatch", "unverifiable"), 0)
    for record in records:
        value = _member(_member(record, "mainTable"), unit_field)
        wrapped = isinstance(value, dict)
        code = _member(value, "fieldValue") if wrapped else value
        if not isinstance(code, str) or not code:
            unit["unverifiable"] += 1
        elif code != corp_name:
            unit["mismatch"] += 1
        else:
            unit["wrapped_match" if wrapped else "scalar_match"] += 1
    report["unit"] = unit
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect one authorized test query without printing records or credentials.")
    parser.add_argument("config", type=Path, help="path to a private probe TOML file")
    args = parser.parse_args(argv)
    try:
        content = read_private_file(args.config, max_bytes=8192)
        config = ProbeConfig.model_validate(tomllib.loads(content.decode("utf-8")))
        token = read_token_file(config.access_token_file)
    except (ConfigError, ValidationError, UnicodeError, tomllib.TOMLDecodeError, RecursionError):
        print("G1 probe: INVALID_CONFIG_OR_TOKEN_FILE", file=sys.stderr)
        return 1
    try:
        report = asyncio.run(inspect_query(config, token))
    except ProbeError as error:
        print(f"G1 probe: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
