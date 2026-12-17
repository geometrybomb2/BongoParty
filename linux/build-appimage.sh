#!/bin/sh
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output=${1:-"$source_dir/dist/BongoParty-Wayland-x86_64.AppImage"}
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
appdir="$temp/BongoParty.AppDir"
conf="$appdir/usr/share/bongoparty"
mkdir -p "$conf/windows" "$conf/linux" "$(dirname "$output")"
for file in bongoparty.py desktop_input.py hyprland.py live2d_backend.py status_notifier.py bongoparty.png; do
    cp "$source_dir/linux/$file" "$conf/linux/"
done
for file in model_import.py webui.py update_check.py model_share.py layers.py pet_layers.py network.py internet_room.py diagnostics.py preferences.py render.py bubble_render.py; do
    cp "$source_dir/windows/$file" "$conf/windows/"
done
cp -R "$source_dir/windows/web" "$conf/windows/"
mkdir -p "$conf/windows/models"
cp -R "$source_dir/windows/models/." "$conf/windows/models/"
cp -R "$source_dir/windows/notices" "$conf/windows/"
cp "$source_dir/linux/AppRun" "$appdir/"
cp "$source_dir/linux/bongoparty.desktop" "$appdir/"
cp "$source_dir/linux/bongoparty.png" "$appdir/"
ln -s bongoparty.png "$appdir/.DirIcon"
chmod +x "$appdir/AppRun"
(cd "$temp" && /usr/local/bin/appimagetool --appimage-extract >/dev/null)
ARCH=x86_64 "$temp/squashfs-root/AppRun" --no-appstream "$appdir" "$output"
