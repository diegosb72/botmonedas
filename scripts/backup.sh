#!/bin/sh
set -eu
umask 077
mkdir -p backups
file="backups/botmonedas-$(date -u +%Y%m%dT%H%M%SZ).dump"
tmp="${file}.tmp"
trap 'rm -f "$tmp"' EXIT HUP INT TERM
docker compose exec -T db pg_dump -U bot -d botmonedas -Fc > "$tmp"
mv "$tmp" "$file"
trap - EXIT HUP INT TERM
printf 'Backup: %s\n' "$file"
