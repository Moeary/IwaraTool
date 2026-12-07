#!/bin/sh
# Run IwaraTool as PUID:PGID (NAS shares usually belong to such a user), not as root.
#
# Started as root (the default): make sure /data belongs to that user, then drop to it.
# Started with --user / user: already: run as is.
set -eu

umask "${UMASK:-022}"

if [ "$(id -u)" = "0" ]; then
    uid="${PUID:-1000}"
    gid="${PGID:-1000}"
    if [ "$uid" = "0" ]; then
        exec "$@"
    fi
    # /data holds settings and the history database: it must be writable. /downloads may be a big
    # share, so only its top folder is checked (fix ownership on the host if needed).
    chown "$uid:$gid" /data 2>/dev/null || true
    find /data -xdev \( ! -user "$uid" -o ! -group "$gid" \) -exec chown "$uid:$gid" {} + 2>/dev/null || true
    # An empty root-owned /downloads is the folder Docker made for a bind mount that did not exist
    # yet (a fresh compose deployment): hand it to the user. A share with files in it is left alone.
    if [ -d /downloads ] && [ "$(stat -c %u /downloads)" = "0" ] && listing="$(ls -A /downloads 2>/dev/null)" \
            && [ -z "$listing" ]; then
        chown "$uid:$gid" /downloads 2>/dev/null || true
    fi
    if [ -d /downloads ] && ! setpriv --reuid="$uid" --regid="$gid" --clear-groups test -w /downloads; then
        echo "iwaratool: /downloads is not writable by $uid:$gid; set PUID/PGID to the share's owner" >&2
    fi
    export HOME=/data
    exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$@"
fi

exec "$@"
