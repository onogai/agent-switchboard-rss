"""RSS-owned state and Compose deployment."""
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

from switchboard_shared import deployment as shared


def deploy(standalone: bool) -> None:
    root = Path(__file__).resolve().parent
    values = shared.read_environment(standalone_name="rss" if standalone else None)
    state = Path(values["SWITCHBOARD_ADDON_STATE_DIR"])
    name, network = values["SWITCHBOARD_ADDON_INSTANCE_NAME"], values["SWITCHBOARD_NETWORK"]
    os.umask(0o077)
    owned = shared.check_namespace(shared.inspect_containers(), name, state, network)
    shared.ensure_network(network, standalone=standalone)

    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    shared.private_directory(state)
    data, secret_dir = state / "data", state / "secrets"
    token, database, marker = secret_dir / "mcptoken", data / "rss.sqlite3", state / ".initialized"
    if not any(state.iterdir()):
        if owned:
            raise shared.DeploymentError("Retained state is missing")
        shared.private_directory(data, create=True)
        shared.private_directory(secret_dir, create=True)
        shared.create_token(token)
    shared.private_directory(data)
    shared.private_directory(secret_dir)
    shared.read_bearer(token, min_length=48)
    if marker.exists() or marker.is_symlink():
        shared.private_file(marker)
        if marker.read_text() != "1\n":
            raise shared.DeploymentError("Invalid initialization marker")
        if not database.is_file():
            raise shared.DeploymentError("Retained database missing")
    if database.exists() or database.is_symlink():
        info = database.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise shared.DeploymentError("Unsafe retained RSS database")
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sources'").fetchone():
                raise shared.DeploymentError("Invalid retained RSS database")

    rendered = shared.single_service_compose(
        (root / "compose.addon.yaml").read_text(), "rss", name,
        standalone_port=8775 if standalone else None)
    shared.compose_up(root, rendered, values)
    marker.write_text("1\n")


if __name__ == "__main__":
    try:
        deploy(sys.argv[1:] == ["--standalone"])
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"RSS deployment failed: {exc}", file=sys.stderr)
        sys.exit(1)
