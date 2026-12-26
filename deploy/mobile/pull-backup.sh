#!/bin/sh
set -eu
umask 077
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$base"
: "${RIME_BACKUP_HOST:?Set RIME_BACKUP_HOST to the SSH server name}"
case "$RIME_BACKUP_HOST" in -*|*[!a-zA-Z0-9.-]*) echo "Invalid host" >&2; exit 1;; esac
mkdir -p snapshots
exec 9>backup.lock
flock -n 9 || exit 0
file=snapshots/$(date +%Y-%m-%d).tar.gz
tmp=snapshots/.incoming
trap 'rm -f "$tmp"; logger -t rime-backup "backup failed or invalid, retained previous copies"' EXIT
# Protect the router's small persistent overlay even on unexpected input.
[ "$(df -k . | awk 'END{print $4}')" -gt 196608 ]
(
    ulimit -f 32768
    exec dbclient -T -q -K 15 -I 120 -o BatchMode=yes -o StrictHostKeyChecking=yes \
      -i "$base/id_ed25519" "rime-backup@$RIME_BACKUP_HOST" export </dev/null
) > "$tmp"
gzip -t "$tmp"
tar -tzf "$tmp" > contents.tmp
grep -qx 'dicts/my_custom.dict.yaml' contents.tmp
grep -qx 'dicts/custom_phrase_double.txt' contents.tmp
if grep -Ev '^(dicts/(my_custom\.dict\.yaml|custom_phrase_double\.txt|blacklist\.txt)|sync/[a-zA-Z0-9_-]+/(my_rime_ice\.userdb\.txt|associations-v1\.json))$' contents.tmp >/dev/null; then
    exit 1
fi
count=$(grep -c '^sync/[^/]*/my_rime_ice\.userdb\.txt$' contents.tmp || true)
# An empty server must never rotate away the last real user data.
if [ "$count" = 0 ] && [ -e has-snapshots ]; then exit 1; fi
if [ "$count" -gt 0 ]; then touch has-snapshots; fi
mv -f "$tmp" "$file"
sha256sum "$file" > "$file.sha256"
mv -f contents.tmp latest.paths
trap - EXIT
ls -1r snapshots/????-??-??.tar.gz | sed -n '15,$p' | while IFS= read -r old; do
    rm -f "$old" "$old.sha256"
done
logger -t rime-backup "verified $file, user snapshots: $count"
echo "backup verified; user snapshots: $count"
