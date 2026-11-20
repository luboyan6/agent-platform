"""Local nginx must use the writable directories prepared by its launchers."""

import re

import pytest
from support.nginx_conf import REPO_ROOT, read_config


@pytest.mark.parametrize("kind", ["client_body", "proxy", "fastcgi", "uwsgi", "scgi"])
def test_local_nginx_temp_path_matches_launchers(kind: str) -> None:
    directory = f"temp/{kind}_temp"
    config = read_config("docker/nginx/nginx.local.conf")
    paths = re.findall(rf"^[ \t]*{kind}_temp_path[ \t]+([^;\n]+);", config, re.M)
    assert paths == [directory]

    for launcher in ("scripts/serve.sh", "scripts/nginx.sh"):
        lines = (REPO_ROOT / launcher).read_text(encoding="utf-8").splitlines()
        assert any(line.startswith("mkdir -p ") and directory in line.split()[2:] for line in lines), f"{launcher} must create {directory} before starting nginx"


def test_local_nginx_runtime_directory_is_gitignored() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/temp/" in gitignore.splitlines()


def test_local_launchers_run_nginx_workers_as_the_calling_user() -> None:
    serve_script = (REPO_ROOT / "scripts/serve.sh").read_text(encoding="utf-8")
    nginx_script = (REPO_ROOT / "scripts/nginx.sh").read_text(encoding="utf-8")
    assert 'NGINX_RUN_USER="$(id -un)"' in serve_script
    assert "-g 'user $NGINX_RUN_USER; daemon off;'" in serve_script
    assert 'NGINX_RUN_USER="$(id -un)"' in nginx_script
    assert '-g "user $NGINX_RUN_USER; daemon off;"' in nginx_script
