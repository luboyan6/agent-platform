import os
import subprocess
import sys
from pathlib import Path

import pytest

from financial_budget_mcp.config import ConfigError, load_settings


def write_secret(path: Path, value: str = "synthetic-discovery-credential-0001") -> Path:
    path.write_text(value + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def write_config(tmp_path: Path, extra: str = "") -> Path:
    secret = write_secret(tmp_path / "discovery.secret")
    query = write_secret(tmp_path / "query.secret", "synthetic-query-credential-000001")
    path = tmp_path / "config.toml"
    path.write_text(
        f'api_origin = "http://oa.example:10600"\ndiscovery_token_file = "{secret.as_posix()}"\nquery_token_file = "{query.as_posix()}"\n'
        + extra,
        encoding="utf-8",
    )
    return path


def test_load_minimal_settings_and_redact_credentials(tmp_path):
    settings = load_settings(write_config(tmp_path))
    assert settings.api_origin == "http://oa.example:10600"
    assert (settings.host, settings.port) == ("127.0.0.1", 8766)
    assert settings.page_size_default == 1
    assert settings.page_size_max == 2
    assert settings.max_response_bytes == 524288
    assert "synthetic-discovery" not in repr(settings)


@pytest.mark.parametrize(
    "origin",
    [
        "file:///tmp/oa",
        "http://user:password@oa.example",
        "http://oa.example/path",
        "http://oa.example?token=secret",
        "http://oa.example/#fragment",
        "http://oa.example:bad",
        "http://oa.example\\evil",
    ],
)
def test_reject_unsafe_origins_without_echoing_values(tmp_path, origin):
    path = write_config(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace("http://oa.example:10600", origin), encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_settings(path)
    assert origin not in str(caught.value)


@pytest.mark.parametrize(
    "extra",
    [
        "unknown_key = true\n",
        "port = 0\n",
        "port = true\n",
        "host = '0.0.0.0'\n",
        "host = 'example.com'\n",
        "page_size_max = 101\n",
        "page_size_default = 11\npage_size_max = 10\n",
        "global_concurrency = 0\n",
        "principal_concurrency = 5\n",
        "request_timeout_seconds = nan\n",
        "connect_timeout_seconds = 40.0\n",
        "tool_timeout_seconds = 1.0\n",
        "max_response_bytes = 0\n",
    ],
)
def test_reject_unknown_or_invalid_settings(tmp_path, extra):
    with pytest.raises(ConfigError):
        load_settings(write_config(tmp_path, extra))


def test_explicit_remote_bind_requires_transport_acknowledgement(tmp_path):
    settings = load_settings(write_config(tmp_path, "host = '0.0.0.0'\nallow_remote_bind = true\n"))
    assert settings.host == "0.0.0.0"


def test_query_and_discovery_tokens_must_differ(tmp_path):
    config = write_config(tmp_path)
    write_secret(tmp_path / "query.secret")
    with pytest.raises(ConfigError, match="must differ"):
        load_settings(config)


def test_business_requires_shared_operator_even_with_valid_application(tmp_path):
    import json

    app = write_secret(tmp_path / "app.secret", json.dumps({"corpid": "corp", "app_key": "key", "app_secret": "secret"}))
    with pytest.raises(ConfigError, match="invalid loaded configuration"):
        load_settings(write_config(tmp_path, "business_queries_enabled = true\n"), app_credentials_file=str(app))


@pytest.mark.parametrize("value", ["", "short", "token with whitespace that is not allowed", "line1\nline2", "x" * 4097])
def test_invalid_secret_is_sanitized(tmp_path, value):
    path = write_config(tmp_path)
    write_secret(tmp_path / "discovery.secret", value)
    with pytest.raises(ConfigError) as caught:
        load_settings(path)
    assert "line1" not in str(caught.value)
    assert "token with" not in str(caught.value)


def test_secret_permissions_and_relative_paths_rejected(tmp_path):
    path = write_config(tmp_path)
    (tmp_path / "discovery.secret").chmod(0o644)
    with pytest.raises(ConfigError):
        load_settings(path)
    path.write_text('api_origin = "http://oa.example"\ndiscovery_token_file = "relative.secret"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)


@pytest.mark.parametrize("content", ["[bad", "discovery_token_file = 'synthetic-secret'", "\udcff"])
def test_malformed_or_missing_config_uses_safe_errors(tmp_path, content):
    path = tmp_path / "config.toml"
    path.write_bytes(content.encode("utf-8", errors="surrogateescape"))
    with pytest.raises(ConfigError) as caught:
        load_settings(path)
    assert "synthetic-secret" not in str(caught.value)
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    "extra",
    [
        'operator = "not-an-id"\n',
        "operator = true\n",
        'allowed_groups = ["a"]\n',
        "users = []\n",
        'principal = "user-1"\n',
    ],
)
def test_invalid_operator_and_removed_personal_binding_fields_are_rejected(tmp_path, extra):
    with pytest.raises(ConfigError):
        load_settings(write_config(tmp_path, extra))


@pytest.mark.skipif(os.name != "posix", reason="POSIX FIFO")
def test_non_regular_credential_file_is_rejected_without_blocking(tmp_path):
    path = write_config(tmp_path)
    secret = tmp_path / "discovery.secret"
    secret.unlink()
    os.mkfifo(secret, mode=0o600)
    with pytest.raises(ConfigError, match="regular"):
        load_settings(path)


def test_cli_fails_without_echoing_invalid_configuration(tmp_path):
    path = tmp_path / "config.toml"
    marker = "synthetic-private-value-must-not-appear"
    path.write_text(f'unknown = "{marker}"\n', encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "financial_budget_mcp"],
        cwd=tmp_path,
        env={"FINANCIAL_BUDGET_CONFIG": str(path), "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert "configuration error:" in result.stderr
    assert marker not in result.stderr
    assert "Traceback" not in result.stderr


def test_business_requires_private_application_file_and_operator(tmp_path):
    import json

    config = write_config(
        tmp_path,
        'business_queries_enabled = true\noperator = "101"\n',
    )
    with pytest.raises(ConfigError):
        load_settings(config)
    app = write_secret(
        tmp_path / "application.secret",
        json.dumps({"corpid": "synthetic-corp", "app_key": "synthetic-key", "app_secret": "synthetic-private-secret"}),
    )
    loaded = load_settings(config, app_credentials_file=str(app))
    assert loaded.business_queries_enabled is True
    assert loaded.app_credentials.app_key.get_secret_value() == "synthetic-key"
    assert "synthetic-private-secret" not in repr(loaded)
    app.chmod(0o644)
    with pytest.raises(ConfigError):
        load_settings(config, app_credentials_file=str(app))


@pytest.mark.parametrize(
    "content",
    [
        '{"app_secret":"synthetic-private-secret"}',
        '{"corpid":"c","app_key":"k","app_secret":"s","extra":"x"}',
        '{"corpid":"c","app_key":"k","app_secret":"s","app_secret":"t"}',
        '{"corpid":"","app_key":"k","app_secret":"s"}',
        "not JSON",
    ],
)
def test_application_file_errors_do_not_disclose_values(tmp_path, content):
    app = write_secret(tmp_path / "application.secret", content)
    with pytest.raises(ConfigError) as caught:
        load_settings(write_config(tmp_path), app_credentials_file=str(app))
    assert "synthetic-private-secret" not in str(caught.value)


def test_cli_reads_application_file_path_from_environment(tmp_path, monkeypatch):
    import json

    from financial_budget_mcp import server

    config = write_config(
        tmp_path,
        'business_queries_enabled = true\noperator = "101"\n',
    )
    app = write_secret(
        tmp_path / "application.secret",
        json.dumps({"corpid": "synthetic-corp", "app_key": "synthetic-key", "app_secret": "synthetic-private-secret"}),
    )
    monkeypatch.setenv("FINANCIAL_BUDGET_CONFIG", str(config))
    monkeypatch.setenv("FINANCIAL_BUDGET_APP_CREDENTIALS_FILE", str(app))
    observed = []
    monkeypatch.setattr(server, "build_http_app", lambda settings: observed.append(settings))
    monkeypatch.setattr(server.uvicorn, "run", lambda *args, **kwargs: None)
    server.main()
    assert observed[0].app_credentials.app_key.get_secret_value() == "synthetic-key"
    assert observed[0].business_queries_enabled is True


def test_relative_application_credentials_are_resolved_from_working_directory(tmp_path, monkeypatch):
    import json

    app = write_secret(tmp_path / "app.secret", json.dumps({"corpid": "corp", "app_key": "key", "app_secret": "secret"}))
    config = write_config(tmp_path)
    monkeypatch.chdir(tmp_path)
    loaded = load_settings(config, app_credentials_file=app.name)
    assert loaded.app_credentials is not None
    assert loaded.app_credentials.corpid.get_secret_value() == "corp"
