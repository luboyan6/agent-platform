#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
release="release-$(date +%Y%m%d-%H%M%S)"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
base="$out/$release"
mkdir -p "$base/config" "$base/runtime" dist
cp deploy/internal-base/{docker-compose.yml,init.sql,prepare.py,README.md} "$base/"
sed "s/RELEASE_DIR/$release/g" deploy/internal-base/upgrade.yml > "$base/upgrade.yml"
for file in .env.local frontend/.env frontend/.env.local; do
    cmp -s .env "$file" || { echo "Environment differs: $file" >&2; exit 1; }
done
# Keep secrets out of image layers and out of Compose's own interpolation file.
cp .env "$base/runtime/.env"
cp config.yaml extensions_config.json "$base/config/"
cp docker/nginx/nginx.conf "$base/"
git ls-files -z --cached --others --exclude-standard skills/public skills/custom |
    tar --null -T - -cf - | tar -xf - -C "$base"
archive="dist/xiaoe-internal-$release.tar.gz"
tar -C "$out" -czf "$out/package.tar.gz" "$release"
mv -n "$out/package.tar.gz" "$archive"
test ! -e "$out/package.tar.gz"
echo "$archive"
