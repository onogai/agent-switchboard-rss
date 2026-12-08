#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${SWITCHBOARD_ADDON_INSTANCE_NAME:?}" "${SWITCHBOARD_ADDON_STATE_DIR:?}" "${SWITCHBOARD_NETWORK:?}" "${HOST_UID:?}" "${HOST_GID:?}"
mode="${1:-integrated}"
[[ "$mode" == integrated || "$mode" == --standalone ]]
umask 077
python3 - <<'PY'
import os, pathlib, re, secrets, stat
name = os.environ["SWITCHBOARD_ADDON_INSTANCE_NAME"]
state = pathlib.Path(os.environ["SWITCHBOARD_ADDON_STATE_DIR"])
if not re.fullmatch(r"[a-z][a-z0-9]{0,62}", name):
    raise SystemExit("Invalid instance name")
if not state.is_absolute() or state.is_symlink() or state.resolve() != state:
    raise SystemExit("Invalid state path")
uid, gid = os.getuid(), os.getgid()
if (uid, gid) != (int(os.environ["HOST_UID"]), int(os.environ["HOST_GID"])):
    raise SystemExit("Unexpected owner")
def private(path, directory):
    s = path.lstat()
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise SystemExit(f"Unexpected file type: {path}")
    if s.st_uid != uid or s.st_mode & 0o077:
        raise SystemExit(f"Insecure ownership or permissions: {path}")
state.mkdir(parents=True, exist_ok=True, mode=0o700)
private(state, True)
data, secret_dir = state / "data", state / "secrets"
token = secret_dir / "mcptoken"
marker = state / ".initialized"
if not any(state.iterdir()):
    data.mkdir(mode=0o700)
    secret_dir.mkdir(mode=0o700)
    with token.open("x") as f:
        f.write(secrets.token_urlsafe(48) + "\n")
private(data, True)
private(secret_dir, True)
private(token, False)
if len(token.read_text().strip()) < 48:
    raise SystemExit("Invalid retained MCP token")
if marker.exists() or marker.is_symlink():
    private(marker, False)
    if not (data / "rss.sqlite3").is_file() or (data / "rss.sqlite3").is_symlink():
        raise SystemExit("Retained database missing")
PY
name="$SWITCHBOARD_ADDON_INSTANCE_NAME"
for id in $(docker ps -aq --filter "label=com.docker.compose.project=$name"); do
  [[ "$(docker inspect --format '{{index .Config.Labels "com.switchboard.addon.state"}}' "$id")" == "$SWITCHBOARD_ADDON_STATE_DIR" ]] || { echo "Foreign project: $name" >&2; exit 1; }
done
if [[ "$mode" == --standalone ]]; then
    docker network inspect "$SWITCHBOARD_NETWORK" >/dev/null 2>&1 || docker network create "$SWITCHBOARD_NETWORK" >/dev/null
fi
rendered="$(mktemp)"
trap 'rm -f "$rendered"' EXIT
python3 - "$rendered" "$mode" <<'PY'
import os, pathlib, sys
source = pathlib.Path("compose.addon.yaml").read_text()
name = os.environ["SWITCHBOARD_ADDON_INSTANCE_NAME"]
source = source.replace("  rss:\n", f"  {name}:\n", 1)
if sys.argv[2] == "--standalone":
    source = source.replace("    restart: unless-stopped\n", '    ports: ["127.0.0.1:8775:8775"]\n    restart: unless-stopped\n', 1)
pathlib.Path(sys.argv[1]).write_text(source)
PY
compose=(docker compose --project-directory "$PWD" --project-name "$name" --env-file /dev/null -f "$rendered")
"${compose[@]}" config --quiet
"${compose[@]}" up -d --build --wait --wait-timeout 180 --remove-orphans
printf '1\n' > "$SWITCHBOARD_ADDON_STATE_DIR/.initialized"
