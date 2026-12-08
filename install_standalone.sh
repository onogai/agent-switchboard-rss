#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export SWITCHBOARD_ADDON_INSTANCE_NAME="${SWITCHBOARD_ADDON_INSTANCE_NAME:-rss}"
export SWITCHBOARD_ADDON_STATE_DIR="${SWITCHBOARD_ADDON_STATE_DIR:-$HOME/.local/share/switchboard-addons/$SWITCHBOARD_ADDON_INSTANCE_NAME}"
export SWITCHBOARD_NETWORK="${SWITCHBOARD_NETWORK:-$SWITCHBOARD_ADDON_INSTANCE_NAME-standalone}"
export HOST_UID="$(id -u)" HOST_GID="$(id -g)"
exec ./install_addon.sh --standalone
