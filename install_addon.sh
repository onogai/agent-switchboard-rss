#!/usr/bin/env bash
# The package owns its deployment; standalone uses this same implementation.
set -euo pipefail
cd "$(dirname "$0")"
: "${SWITCHBOARD_ADDON_INSTANCE_NAME:?}" "${SWITCHBOARD_ADDON_STATE_DIR:?}" "${SWITCHBOARD_NETWORK:?}" "${HOST_UID:?}" "${HOST_GID:?}"
mode="${1:-integrated}"
[[ "$mode" == integrated || "$mode" == --standalone ]]
umask 077
# Ignore implicit Compose options from the caller.
for key in "${!COMPOSE_@}"; do unset "$key"; done
rendered=$(mktemp)
trap 'rm -f "$rendered"' EXIT
python3 - "$rendered" "$mode" <<'PY'
import json, os, re, secrets, sqlite3, stat, subprocess, sys
from pathlib import Path

name = os.environ["SWITCHBOARD_ADDON_INSTANCE_NAME"]
state = Path(os.environ["SWITCHBOARD_ADDON_STATE_DIR"])
network = os.environ["SWITCHBOARD_NETWORK"]
standalone = sys.argv[2] == "--standalone"
uid, gid = os.getuid(), os.getgid()
if (not re.fullmatch(r"[a-z][a-z0-9]{0,29}", name)
        or name in {"mcp", "switchboard", "local"}):
    raise SystemExit("Invalid or reserved instance name")
if (uid <= 0 or gid <= 0 or (uid, gid) !=
        (int(os.environ["HOST_UID"]), int(os.environ["HOST_GID"]))):
    raise SystemExit("Deployment requires the non-root state owner")
if not state.is_absolute() or state != state.resolve():
    raise SystemExit("Unsafe state path")
if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", network):
    raise SystemExit("Invalid Docker network name")

def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()

def private(path, directory=False):
    info = path.lstat()
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or info.st_uid != uid or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
            or (not directory and info.st_nlink != 1)):
        raise SystemExit(f"Unsafe private state: {path.name}")

# All containers, including stopped ones, participate in project/alias ownership.
ids = docker("ps", "-aq").split()
owned = []
for row in json.loads(docker("inspect", *ids)) if ids else []:
    labels = row["Config"].get("Labels") or {}
    if labels.get("com.docker.compose.project") == name:
        if labels.get("com.switchboard.addon.state") != str(state):
            raise SystemExit("Foreign Compose project")
        owned.append(row)
        continue
    endpoint = (row["NetworkSettings"].get("Networks") or {}).get(network)
    if endpoint is not None:
        aliases = {row["Name"].lstrip("/"), labels.get("com.docker.compose.service"),
                   *(endpoint.get("Aliases") or []), *(endpoint.get("DNSNames") or [])}
        if name in aliases:
            raise SystemExit("Instance hostname collides with existing endpoint")

if network not in docker("network", "ls", "--format", "{{.Name}}").splitlines():
    if not standalone:
        raise SystemExit("Switchboard network is absent")
    docker("network", "create", network)

state.mkdir(parents=True, mode=0o700, exist_ok=True)
private(state, True)
data, secret_dir = state / "data", state / "secrets"
token, database, marker = secret_dir / "mcptoken", data / "rss.sqlite3", state / ".initialized"
if not any(state.iterdir()):
    if owned:
        raise SystemExit("Retained state is missing")
    data.mkdir(mode=0o700)
    secret_dir.mkdir(mode=0o700)
    with token.open("x") as handle:
        handle.write(secrets.token_urlsafe(48) + "\n")
private(data, True)
private(secret_dir, True)
private(token)
if not re.fullmatch(r"[A-Za-z0-9_-]{48,}={0,2}\n?", token.read_text()):
    raise SystemExit("Invalid retained MCP token")
if marker.exists() or marker.is_symlink():
    private(marker)
    if marker.read_text() != "1\n":
        raise SystemExit("Invalid initialization marker")
    if not database.is_file():
        raise SystemExit("Retained database missing")
if database.exists() or database.is_symlink():
    # Store opens SQLite read/write and creates missing tables. Refuse an empty,
    # symlinked or unrelated existing DB before it can appear as fresh state.
    info = database.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1:
        raise SystemExit("Unsafe retained RSS database")
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sources'").fetchone():
            raise SystemExit("Invalid retained RSS database")

# Compose does not interpolate mapping keys. Rename the sole service in the
# package's own fixed template so implicit aliases cannot collide.
source = Path("compose.addon.yaml").read_text()
if source.count("  rss:\n") != 1:
    raise SystemExit("Unexpected RSS Compose template")
replacement = f"  {name}:\n"
if standalone:
    replacement += '    ports: ["127.0.0.1:8775:8775"]\n'
Path(sys.argv[1]).write_text(source.replace("  rss:\n", replacement, 1))
PY
compose=(docker compose --project-directory "$PWD" --project-name "$SWITCHBOARD_ADDON_INSTANCE_NAME" --env-file /dev/null -f "$rendered")
"${compose[@]}" config --quiet
# Standalone may be redeployed without Switchboard. Stop old writers first.
"${compose[@]}" stop
"${compose[@]}" up -d --build --wait --wait-timeout 180 --remove-orphans
printf '1\n' > "$SWITCHBOARD_ADDON_STATE_DIR/.initialized"
