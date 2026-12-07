FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv python3-gi python3-gi-cairo python3-pil python3-cryptography python3-paho-mqtt python3-evdev gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 gir1.2-webkit2-4.1 sway dbus curl ca-certificates squashfs-tools file git gh grim fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -o /usr/local/bin/appimagetool && chmod +x /usr/local/bin/appimagetool
