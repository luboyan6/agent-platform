import json
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr

from financial_budget_mcp.probe import ProbeConfig, ProbeError, inspect_query, main

TEST_TOKEN = "synthetic-oa-access-token-001"


def make_config(**updates):
    return ProbeConfig.model_validate(
        {
            "api_origin": "https://oa.example",
            "access_token_file": "/unused",
            "interface": "zjysjh",
            "datajson_encoding": "json-object",
            "operator": "12345678901234567890",
            "corp_name": "SYNTHETIC-ORGANIZATION",
            **updates,
        }
    )


@pytest.mark.parametrize(
    ("interface", "encoding", "unit_field"),
    [
        ("zjysjh", "json-object", "corp_name"),
        ("zjyszxmx", "json-string", "corp_name"),
        ("zjyszxmx", "form", "corp_name"),
    ],
)
async def test_probe_posts_a_single_scoped_page_and_emits_counts(interface, encoding, unit_field):
    config = make_config(interface=interface, datajson_encoding=encoding)
    requests = []

    def upstream(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url == f"https://oa.example/papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList/{interface}"
        assert request.headers["accessToken"] == TEST_TOKEN
        if encoding == "form":
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            datajson = json.loads(parse_qs(request.content.decode())["datajson"][0])
        else:
            assert request.headers["content-type"] == "application/json"
            datajson = json.loads(request.content)["datajson"]
            if encoding == "json-string":
                datajson = json.loads(datajson)
        assert datajson == {
            "header": {"operator": config.operator},
            "mainTable": {unit_field: config.corp_name},
            "pageInfo": {"pageNo": "1", "pageSize": "1"},
        }
        return httpx.Response(
            200,
            json={
                "datajson": {
                    "status": "true",
                    "datas": [
                        {
                            "mainTable": {unit_field: config.corp_name, "name": "SYNTHETIC-PERSON"},
                            "detail1": [{"amount": "987654321.12345"}],
                        },
                        {"mainTable": {unit_field: {"fieldValue": config.corp_name, "fieldOptionName": "SENSITIVE-LABEL"}}, "detail1": []},
                        {"mainTable": {unit_field: "OTHER-ORG"}, "detail1": None},
                        {"mainTable": {}, "detail2": [{"amount": 0}]},
                    ],
                },
                "SENSITIVE-UNKNOWN-KEY": TEST_TOKEN,
            },
        )

    report = await inspect_query(config, SecretStr(TEST_TOKEN), transport=httpx.MockTransport(upstream))
    assert len(requests) == 1
    assert report["http_status"] == 200
    envelope = report["envelopes"]["datajson"]
    assert envelope["records"] == 4
    assert envelope["unit"] == {"scalar_match": 1, "wrapped_match": 1, "mismatch": 1, "unverifiable": 1}
    assert envelope["nodes"]["detail1"] == {"array": 2, "null": 1, "missing": 1}
    assert envelope["status"] == {"kind": "string", "documented_value": "true"}
    rendered = json.dumps(report)
    for private in [
        TEST_TOKEN,
        config.operator,
        config.corp_name,
        "OTHER-ORG",
        "SYNTHETIC-PERSON",
        "987654321.12345",
        "SENSITIVE-LABEL",
        "SENSITIVE-UNKNOWN-KEY",
        "oa.example",
    ]:
        assert private not in rendered


async def test_redirect_and_ambiguous_json_are_observations_without_retry():
    calls = 0

    def upstream(request):
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://unrelated.example"}, content=b'{"datajson":{},"datajson":{}}')

    report = await inspect_query(make_config(), SecretStr(TEST_TOKEN), transport=httpx.MockTransport(upstream))
    assert calls == 1
    assert report["http_status"] == 302
    assert report["body_kind"] == "invalid_json"
    assert "Location" not in json.dumps(report)


async def test_probe_reports_nested_empty_data_separately_from_failure_and_missing():
    def upstream(request):
        return httpx.Response(
            200,
            json={
                "message": {"code": "0", "msg": "secret message"},
                "data": {"datajson": {"status": False, "datas": []}},
            },
        )

    report = await inspect_query(make_config(), SecretStr(TEST_TOKEN), transport=httpx.MockTransport(upstream))
    assert report["message_code"]["documented_value"] == "0"
    assert report["envelopes"]["datajson"] == {"kind": "missing"}
    assert report["envelopes"]["data.datajson"]["records"] == 0
    assert report["envelopes"]["data.datajson"]["status"]["documented_value"] == "false"
    assert "secret message" not in json.dumps(report)


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        (httpx.Response(200, content=b"x" * (512 * 1024 + 1)), "RESPONSE_TOO_LARGE"),
        (httpx.Response(200, content=b"x", headers={"Content-Encoding": "br"}), "UNSUPPORTED_CONTENT_ENCODING"),
        (httpx.ReadTimeout("contains sensitive details"), "UPSTREAM_TIMEOUT"),
    ],
)
async def test_probe_bounds_and_sanitizes_failures(outcome, code):
    def upstream(request):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with pytest.raises(ProbeError, match=f"^{code}$"):
        await inspect_query(make_config(), SecretStr(TEST_TOKEN), transport=httpx.MockTransport(upstream))


def test_cli_requires_private_config_and_sanitizes_invalid_values(tmp_path, capsys):
    config = tmp_path / "probe.toml"
    config.write_text('operator = "SYNTHETIC-PRIVATE-PERSONNEL"', encoding="utf-8")
    for mode in (0o644, 0o600):
        config.chmod(mode)
        assert main([str(config)]) == 1
        out = capsys.readouterr()
        assert not out.out
        assert out.err == "G1 probe: INVALID_CONFIG_OR_TOKEN_FILE\n"
