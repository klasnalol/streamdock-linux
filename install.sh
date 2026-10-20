#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-}" in
    --udev)
        sudo install -m 0644 "$repo_dir/packaging/70-streamdock-n3.rules" /etc/udev/rules.d/70-streamdock-n3.rules
        sudo udevadm control --reload-rules
        printf '%s\n' 'Rule installed. Unplug and reconnect the Mirabox N3.'
        exit 0
        ;;
    --service)
        mkdir -p "$HOME/.config/systemd/user"
        install -m 0644 "$repo_dir/packaging/streamdock-linux.service" "$HOME/.config/systemd/user/streamdock-linux.service"
        systemctl --user daemon-reload
        printf '%s\n' 'Service installed. Start with: systemctl --user enable --now streamdock-linux'
        exit 0
        ;;
    "") ;;
    *) printf '%s\n' 'Usage: ./install.sh [--udev | --service]' >&2; exit 2 ;;
esac
if command -v uv >/dev/null 2>&1; then
    uv venv --system-site-packages "$repo_dir/.venv"
    uv pip install --python "$repo_dir/.venv/bin/python" -e "$repo_dir"
else
    python3 -m venv --system-site-packages "$repo_dir/.venv"
    "$repo_dir/.venv/bin/python" -m pip install -e "$repo_dir"
fi
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sfn "$repo_dir/run.sh" "$HOME/.local/bin/streamdock-linux"
install -m 0644 "$repo_dir/packaging/streamdock-linux.desktop" "$HOME/.local/share/applications/streamdock-linux.desktop"
printf '%s\n' 'Installed. Launch: streamdock-linux' 'For N3 access: ./install.sh --udev'
