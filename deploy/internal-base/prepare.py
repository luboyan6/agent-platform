"""Create local runtime files on first deployment. Never replace existing secrets."""
import os
import secrets
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
os.umask(0o077)
if not Path(".env").exists():
    with Path(".env").open("x") as file:
        for name in (
            "PG_ROOT_PASSWORD", "APP_DB_PASSWORD", "LF_DB_PASSWORD", "REDIS_PASSWORD",
            "CH_PASSWORD", "MINIO_PASSWORD", "LF_SALT", "LF_ENCRYPTION_KEY",
            "LF_AUTH_SECRET", "LF_PUBLIC", "LF_SECRET", "LF_ADMIN_PASSWORD",
            "INTERNAL_TOKEN",
        ):
            file.write(f"{name}={secrets.token_hex(32)}\n")
        file.write("LF_ADMIN_EMAIL=\n")
print("请在 .env 中填写 LF_ADMIN_EMAIL。")
