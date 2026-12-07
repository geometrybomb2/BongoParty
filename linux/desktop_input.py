"""Read only explicitly configured devices and queue press events in memory."""
from pathlib import Path
import queue
import re
import selectors

from evdev import InputDevice, ecodes


def key_map():
    result = {}
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
        result[getattr(ecodes, f"KEY_{letter}")] = ord(letter)
    for i in range(1, 25):
        if i != 9:
            result[getattr(ecodes, f"KEY_F{i}")] = 111 + i
    for name, value in {
        "ENTER":13,"ESC":27,"SPACE":32,"TAB":9,"BACKSPACE":8,"DELETE":46,
        "LEFT":37,"UP":38,"RIGHT":39,"DOWN":40,"LEFTSHIFT":16,"RIGHTSHIFT":16,
        "LEFTCTRL":17,"RIGHTCTRL":17,"LEFTALT":18,"RIGHTALT":18,"CAPSLOCK":20,
        "MINUS":189,"EQUAL":187,"LEFTBRACE":219,"RIGHTBRACE":221,"BACKSLASH":220,
        "SEMICOLON":186,"APOSTROPHE":222,"GRAVE":192,"COMMA":188,"DOT":190,"SLASH":191,
    }.items():
        result[getattr(ecodes, f"KEY_{name}")] = value
    return result


def watch(paths, output, stop):
    devices = []
    opened = set()
    keys = key_map()
    mouse = {ecodes.BTN_LEFT:"0", ecodes.BTN_MIDDLE:"1", ecodes.BTN_RIGHT:"2",
             ecodes.BTN_SIDE:"3", ecodes.BTN_EXTRA:"4"}

    def publish(event):
        try:
            output.put_nowait(event)
        except queue.Full:
            pass

    with selectors.DefaultSelector() as selector:
        for path in paths:
            try:
                resolved = Path(path).resolve(strict=True)
                if resolved.parent != Path("/dev/input") or not re.fullmatch(r"event[0-9]+", resolved.name):
                    raise ValueError("ожидалось устройство /dev/input/eventN")
                if resolved in opened:
                    continue
                device = InputDevice(str(resolved))
                devices.append(device)
                opened.add(resolved)
                selector.register(device.fd, selectors.EVENT_READ, device)
            except (OSError, ValueError) as error:
                publish(("notice", f"Устройство ввода недоступно: {error}", ""))
        try:
            while selector.get_map() and not stop.is_set():
                for selected, _ in selector.select(.25):
                    try:
                        for event in selected.data.read():
                            if event.type != ecodes.EV_KEY or event.value != 1:
                                continue
                            if event.code in mouse:
                                code = mouse[event.code]
                                publish(("mouse", code, "right" if code == "0" else "mouse2"))
                            elif event.code < ecodes.BTN_MISC and event.code != ecodes.KEY_F9:
                                publish(("key", f"vk:{keys[event.code]}" if event.code in keys else "", "left"))
                    except BlockingIOError:
                        continue
                    except OSError:
                        selector.unregister(selected.fd)
        finally:
            for device in devices:
                device.close()
