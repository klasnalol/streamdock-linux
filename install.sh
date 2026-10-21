#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
autostart=false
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
    --autostart) autostart=true ;;
    --no-autostart)
        rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/streamdock-linux.desktop"
        printf '%s\n' 'Login autostart disabled. The running app is unchanged.'
        exit 0
        ;;
    "") ;;
    *) printf '%s\n' 'Usage: ./install.sh [--udev | --service | --autostart | --no-autostart]' >&2; exit 2 ;;
esac
if command -v uv >/dev/null 2>&1; then
    if [[ ! -x "$repo_dir/.venv/bin/python" ]]; then
        uv venv --system-site-packages "$repo_dir/.venv"
    fi
    uv pip install --python "$repo_dir/.venv/bin/python" -e "$repo_dir"
else
    if [[ ! -x "$repo_dir/.venv/bin/python" ]]; then
        python3 -m venv --system-site-packages "$repo_dir/.venv"
    fi
    "$repo_dir/.venv/bin/python" -m pip install -e "$repo_dir"
fi
mkdir -p "$HOME/.local/bin"
ln -sfn "$repo_dir/run.sh" "$HOME/.local/bin/streamdock-linux"
desktop_args=(--launcher "$repo_dir/run.sh")
if "$autostart"; then
    desktop_args+=(--autostart)
fi
"$repo_dir/.venv/bin/python" -m streamdock_linux.desktop "${desktop_args[@]}"
printf '%s\n' 'Installed. Launch: streamdock-linux' 'For N3 access: ./install.sh --udev'
if "$autostart"; then
    printf '%s\n' 'Login autostart enabled. Start in the tray now: streamdock-linux --tray'
fi
