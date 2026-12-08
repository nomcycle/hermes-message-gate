#!/bin/bash
# Install the message-gate plugin into a Hermes data folder (the folder Hermes uses as HERMES_HOME:
# it holds config.yaml and .env; for the Docker image it is the host folder mounted at /opt/data).
#   usage: ./install.sh HERMES_DATA_DIR         example: sudo ./install.sh /srv/hermes
# Copies the plugin's files to HERMES_DATA_DIR/plugins/message-gate with the owner of that data
# folder. An existing gate.json (your settings) is kept; without one, gate.example.json is copied
# to gate.json for you to edit. It does not enable the plugin, change .env or restart Hermes:
# those steps are printed at the end, because they differ per setup.
set -euo pipefail
DATA=${1:?usage: ./install.sh HERMES_DATA_DIR}
HERE=$(cd "$(dirname "$0")" && pwd)
TARGET=$DATA/plugins/message-gate
FILES="plugin.yaml __init__.py config.py addressing.py judge.py gate.py judge_eval.py eval_cases.json"

test -f "$DATA/config.yaml" || { echo "$DATA has no config.yaml: is it the Hermes data folder?"; exit 1; }
for f in $FILES; do test -f "$HERE/message_gate/$f" || { echo "missing message_gate/$f next to install.sh"; exit 1; }; done
OWNER=$(stat -c %u:%g "$DATA/config.yaml")
copy() { install -o "${OWNER%:*}" -g "${OWNER#*:}" -m 644 "$1" "$2"; }

for dir in "$DATA/plugins" "$TARGET"; do
  test -d "$dir" || install -d -o "${OWNER%:*}" -g "${OWNER#*:}" -m 755 "$dir"
done
for f in $FILES; do copy "$HERE/message_gate/$f" "$TARGET/$f"; done
for f in gate.example.json README.md; do copy "$HERE/$f" "$TARGET/$f"; done
if [ -f "$TARGET/gate.json" ]; then
  echo "kept your settings: $TARGET/gate.json"
else
  copy "$HERE/gate.example.json" "$TARGET/gate.json"
  echo "created $TARGET/gate.json from the example: edit it before enabling the plugin"
fi

cat <<NEXT

Installed in $TARGET. Next steps (see README.md):
  1. Edit $TARGET/gate.json: your agent's ID and name, the rooms, the humans, the other bots.
  2. Enable the plugin:   hermes plugins enable message-gate
     (Docker: docker exec -u <uid of the data folder> <container> hermes plugins enable message-gate)
  3. Restart Hermes, mention your agent once in a gated room, and check the gateway log for a line
     "message-gate: pass from ...". That proves the gate runs.
  4. Only then add the room to MATRIX_FREE_RESPONSE_ROOMS in .env and restart again.
NEXT
