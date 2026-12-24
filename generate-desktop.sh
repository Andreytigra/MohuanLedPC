#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
template="$project_dir/mohuanled.desktop.template"
applications_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
desktop_file="$applications_dir/mohuanled.desktop"

mkdir -p "$applications_dir"

sed "s|@PROJECT_DIR@|$project_dir|g" "$template" > "$desktop_file"
chmod +x "$desktop_file"

echo "Installed: $desktop_file"
