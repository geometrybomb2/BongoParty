import argparse
import base64
import io
import importlib.util
import json
import os
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell

try:
    Gtk.Window.set_default_icon_from_file(str(Path(__file__).with_name("bongoparty.png")))
except (GLib.Error, OSError):
    pass
from PIL import Image

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "windows"))
os.environ.setdefault("LOCALAPPDATA", str(Path.home()))
import webui
from model_share import ModelShare, model_key
from network import Client, Relay, ROOM_LIMIT
from diagnostics import event, error_details
import preferences
from pet_layers import LayerState, load_images, matching, read_document

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "BongoParty"
webui.DATA = DATA
MODES = ["Интернет", "Локальная сеть / VPN"]
SIZE = (200, 160)


def read_json(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    temporary.replace(path)


def png_uri(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


def lan_address(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return f"{probe.getsockname()[0]}:{port}"
        except OSError:
            return f"127.0.0.1:{port}"


class Surface:
    def __init__(self, owner, slot, position_key):
        self.owner = owner
        self.position_key = position_key
        self.window = Gtk.Window()
        self.window.set_app_paintable(True)
        self.window.set_visual(self.window.get_screen().get_rgba_visual())
        GtkLayerShell.init_for_window(self.window)
        GtkLayerShell.set_namespace(self.window, "bongoparty-pet")
        GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(self.window, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self.window, GtkLayerShell.Edge.RIGHT, True)
        self.right, self.bottom = 12 + slot % 3 * 210, 12 + slot // 3 * 200
        saved = preferences.position(owner.saved_positions, position_key)
        screen = Gdk.Screen.get_default()
        if saved and 0 <= saved[0] < screen.get_width() and 0 <= saved[1] < screen.get_height():
            self.right, self.bottom = saved
        self.place()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.picture = Gtk.Image()
        self.bubbles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(self.bubbles, False, False, 0)
        self.seen_chat = set()
        self.chat_entries = []
        self.label = Gtk.Label()
        self.label.set_ellipsize(3)
        self.label.set_max_width_chars(23)
        badge = Gtk.EventBox()
        badge.get_style_context().add_class("pet-badge")
        badge.add(self.label)
        badge.connect("button-press-event", self.press)
        badge.connect("button-release-event", self.release)
        badge.connect("motion-notify-event", self.drag)
        badge.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        picture_hit = Gtk.EventBox()
        picture_hit.set_visible_window(False)
        picture_hit.add(self.picture)
        picture_hit.connect('button-press-event', self.press)
        picture_hit.connect('button-release-event', self.release)
        picture_hit.connect('motion-notify-event', self.drag)
        picture_hit.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        box.pack_start(picture_hit, False, False, 0)
        box.pack_start(badge, False, False, 0)
        self.window.add(box)
        self.drag_origin = None
        self.dragged = False
        self.previous = None
        self.draw(Image.new("RGBA", SIZE))
        self.window.show_all()
        self.options()

    def place(self):
        GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.RIGHT, self.right)
        GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.BOTTOM, self.bottom)

    def press(self, _widget, event):
        if event.button == 3:
            self.owner.open_settings()
            return True
        if event.button == 1:
            self.drag_origin = event.x, event.y, self.right, self.bottom
            self.dragged = False
            return True
        return False

    def drag(self, _widget, event):
        if self.drag_origin and not self.owner.locked:
            x, y, _, _ = self.drag_origin
            if abs(x - event.x) + abs(y - event.y) > 3:
                self.dragged = True
            self.right = max(0, round(self.right + x - event.x))
            self.bottom = max(0, round(self.bottom + y - event.y))
            self.place()
        return False

    def release(self, *_):
        if self.drag_origin is not None:
            if self.dragged:
                self.owner.remember_position(self.position_key, self.right, self.bottom)
            else:
                self.owner.ask_chat()
        self.drag_origin = None

    def update_chat(self, messages, now):
        for msg in messages:
            if msg['id'] not in self.seen_chat:
                self.seen_chat.add(msg['id'])
                age = time.time() - msg['time']
                if -15 <= age < 15:
                    label = Gtk.Label(label=msg['text'])
                    label.set_line_wrap(True)
                    label.set_max_width_chars(28)
                    label.get_style_context().add_class('chat-bubble')
                    background, color = webui.bubble_image_path()
                    if background.is_file():
                        provider = Gtk.CssProvider()
                        provider.load_from_data(('.chat-bubble { background-color: transparent; color: ' + color + '; background-image: url("' + background.as_uri() + '"); background-size: 100% 100%; }').encode())
                        label.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
                    self.bubbles.pack_start(label, False, False, 0)
                    label.show()
                    self.chat_entries.append((now + 15 - max(0, age), label))
        while len(self.chat_entries) > 3:
            self.chat_entries.pop(0)[1].destroy()
        while self.chat_entries and self.chat_entries[0][0] <= now:
            self.chat_entries.pop(0)[1].destroy()

    def options(self):
        self.window.set_visible(self.owner.visible)
        self.window.set_opacity(self.owner.opacity / 100)
        self.window.get_window().set_pass_through(self.owner.game_mode)

    def draw(self, image):
        pixels = image.tobytes()
        if pixels == self.previous:
            return
        self.previous = pixels
        pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB, True,
                                                  8, *image.size, image.width * 4)
        self.picture.set_from_pixbuf(pixbuf)


class Party(webui.DesktopUI):
    def __init__(self, settings):
        self.app = self
        from update_check import Checker
        self.updates = Checker()
        self.token = secrets.token_urlsafe(24)
        self.actions = queue.Queue(24)
        self.start_results = queue.Queue()
        self.inputs = queue.Queue(256)
        self.stop = threading.Event()
        self.preview_cache = {}
        self.live = None
        self.live_available = all(importlib.util.find_spec(name) for name in ("pygame", "live2d", "OpenGL"))
        self.models, self.identities, self.by_key = {}, {}, {}
        self.pets = {}
        self.relay = self.client = self.share = None
        self.busy = False
        self.generation = 0
        self.address = self.code = ""
        self.mode = MODES[0]
        self.nick = os.environ.get("USER", "Игрок")[:20]
        self.status = "Выберите питомца или создайте своего в конструкторе."
        saved_count = read_json(DATA/"count.json", 0)
        self.count = max(0, min(2**53-1, saved_count)) if type(saved_count) is int else 0
        self.saved = read_json(DATA/"room.json", {})
        if not isinstance(self.saved, dict):
            self.saved = {}
        self.settings_path = DATA / "settings.json"
        self.saved_settings = preferences.load(self.settings_path)
        self.hidden_models = set(self.saved_settings.get("hidden_models", []))
        positions = self.saved_settings.get("positions")
        self.saved_positions = positions if isinstance(positions, dict) else {}
        self.nick = preferences.string(self.saved_settings, "nick",
                                       preferences.string(self.saved, "nick", self.nick, 48), 48)
        self.mode = self.saved_settings.get("mode") if self.saved_settings.get("mode") in MODES else self.mode
        self.address = preferences.string(self.saved_settings, "address", "", 200)
        self.code = preferences.string(self.saved_settings, "code", "", 512)
        self.visible = preferences.boolean(self.saved_settings, "visible", True)
        self.locked = preferences.boolean(self.saved_settings, "locked", False)
        self.game_mode = preferences.boolean(self.saved_settings, "game_mode", False)
        self.opacity = preferences.integer(self.saved_settings, "opacity", 100, 10, 100)
        self.scale = preferences.integer(self.saved_settings, "scale", 100, 50, 200)
        self.cursor = (0., 0.)
        self.last_sent = None
        self.cursor_inbox = queue.Queue(1)
        for directory in (SOURCE/"windows/models", DATA/"Модели", DATA/"designs"):
            if directory == DATA/"Модели":
                directory.mkdir(parents=True, exist_ok=True)
            for path in sorted(directory.rglob("*.model3.json")):
                try:
                    if str(path.resolve()) not in self.hidden_models and (read_document(path) or self.live_available):
                        self.select_model(path)
                except (ValueError, KeyError, TypeError, OSError):
                    continue
        for path in read_json(DATA/"imports.json", []):
            try:
                if isinstance(path, str) and str(Path(path).resolve()) not in self.hidden_models and (self.live_available or read_document(path)):
                    self.select_model(Path(path))
            except (OSError, ValueError, TypeError, KeyError):
                continue
        self.model = next((name for name in self.models if name.startswith("JaneDoe — конструктор")), next(iter(self.models), ""))
        saved_model = self.saved_settings.get("model")
        if isinstance(saved_model, str) and saved_model in self.models:
            self.model = saved_model
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.url = f"{self.origin}/{self.token}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        GLib.timeout_add(33, self.tick_logged)
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            threading.Thread(target=self.follow_hyprland, daemon=True).start()
        else:
            self.status += " Глобальный курсор доступен в Hyprland."
        input_devices = settings.input_device
        if not input_devices:
            input_devices = [str(path) for path in sorted(Path("/dev/input").glob("event*"))
                             if os.access(path, os.R_OK)]
            if not input_devices:
                self.status += " Нет доступа к устройствам ввода. Проверьте права на /dev/input/event*."
        if input_devices:
            from desktop_input import watch
            threading.Thread(target=watch, args=(input_devices, self.inputs, self.stop), daemon=True).start()
        self.settings_window = None
        self.tray = None
        try:
            from status_notifier import Tray
            self.tray = Tray(Path(__file__).with_name("bongoparty.png"), self.open_settings, self.reset_positions)
        except (GLib.Error, OSError, TypeError):
            pass
        if not settings.no_browser:
            self.open_settings()

    def save_settings(self):
        data = dict(nick=self.nick, model=self.model, mode=self.mode, address=self.address,
                    code=self.code, visible=self.visible, locked=self.locked,
                    game_mode=self.game_mode, opacity=self.opacity, scale=self.scale,
                    positions=self.saved_positions, hidden_models=sorted(self.hidden_models))
        try:
            preferences.save(self.settings_path, data)
        except OSError:
            self.status = "Не удалось сохранить настройки."

    def remember_position(self, key, right, bottom):
        self.saved_positions[key] = [right, bottom]
        self.save_settings()

    def ask_chat(self):
        if not self.client or self.game_mode:
            return
        dialog = Gtk.Dialog(title='Сообщение в комнату', transient_for=self.settings_window, flags=0)
        dialog.add_button('Отмена', Gtk.ResponseType.CANCEL)
        dialog.add_button('Отправить', Gtk.ResponseType.OK)
        entry = Gtk.Entry()
        entry.set_max_length(180)
        entry.set_activates_default(True)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.get_content_area().pack_start(entry, True, True, 10)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            try:
                self.client.chat(entry.get_text())
            except (ValueError, ConnectionError, queue.Full) as error:
                self.status = str(error)
        dialog.destroy()

    def reset_positions(self):
        self.saved_positions.clear()
        screen = Gdk.Screen.get_default()
        columns = max(1, screen.get_width() // 210)
        for pet in self.pets.values():
            surface = pet["surface"]
            row, column = divmod(pet["slot"], columns)
            surface.right = min(max(0, screen.get_width() - 210), 12 + column * 210)
            surface.bottom = min(max(0, screen.get_height() - 200), 12 + row * 200)
            surface.drag_origin = None
            surface.place()
            self.saved_positions[surface.position_key] = [surface.right, surface.bottom]
        self.save_settings()

    def select_model(self, path):
        self.hidden_models.discard(str(path.resolve()))
        key = model_key(path)
        name = f'{path.name.removesuffix(".model3.json")} · {key[:8]}'
        self.models[name] = path
        self.by_key[key] = path
        self.identities[path] = key
        self.model = name

    def open_settings(self):
        if self.settings_window is None:
            gi.require_version("WebKit2", "4.1")
            from gi.repository import WebKit2

            window = Gtk.Window(title="BongoParty")
            window.set_default_size(1120, 780)
            window.connect("delete-event", self.hide_settings)
            view = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
            window.add(view)
            view.load_uri(self.url)
            self.settings_window = window
            window.show_all()
        self.settings_window.present()

    def hide_settings(self, window, _event):
        if (self.tray and self.tray.available) or (self.pets and self.visible and not self.game_mode):
            self.settings_window = None
            window.destroy()
        else:
            window.iconify()
        return True

    def state(self):
        return dict(nick=self.nick, model=self.model, models=list(self.models), mode=self.mode,
                    modes=MODES, address=self.address, code=self.code, status=self.status,
                    busy=self.busy, connected=self.client is not None, count=len(self.pets),
                    savedRoom=bool(self.saved), maxPlayers=ROOM_LIMIT, linux=True, layeredOnly=not self.live_available,
                    visible=self.visible, opacity=self.opacity, scale=self.scale,
                    locked=self.locked, gameMode=self.game_mode, autostart=webui.autostart_enabled(),
                    updateStatus=self.updates.message, updateAvailable=self.updates.available,
                    bubbleStyle=webui.bubble_style(), hasCustomBubble=(DATA / 'bubble.png').is_file())

    def dispatch(self, data):
        action = data.get("action")
        if action == "state":
            return self.state()
        if action == "check-update":
            self.updates.check()
            return self.state()
        if action == 'open-update':
            from update_check import RELEASES
            webui.webbrowser.open(RELEASES)
            return self.state()
        if action == 'bubble-image':
            webui.save_bubble_image(data.get('image'))
            return self.state()
        if action == 'bubble-style':
            webui.set_bubble_style(data.get('style'))
            return self.state()
        if action == 'reset-positions':
            self.reset_positions()
            return self.state()
        if action == "import-package":
            if self.busy: raise ValueError("Выйдите из комнаты перед импортом.")
            from model_import import import_package
            path = import_package(data, DATA / "imports")
            if not self.live_available and not read_document(path):
                raise ValueError("Для Live2D установите дополнение; модели конструктора поддерживаются.")
            self.select_model(path)
            imports = read_json(DATA / "imports.json", [])
            save_json(DATA / "imports.json", sorted({*imports, str(path)}))
            self.save_settings()
            return self.state()
        if action == "remove-model":
            if self.busy:
                raise ValueError("Выйдите из комнаты перед удалением модели.")
            name = data.get("model")
            if not isinstance(name, str) or name not in self.models:
                raise ValueError("Модель не найдена.")
            self.hidden_models.add(str(self.models[name].resolve()))
            del self.models[name]
            if self.model == name:
                self.model = next(iter(self.models), "")
            self.save_settings()
            return self.state()
        if action == "preferences" and not self.busy:
            for key, limit in (("nick", 48), ("address", 200), ("code", 512)):
                value = data.get(key)
                if isinstance(value, str) and len(value) <= limit:
                    setattr(self, key, value)
            if data.get("mode") in MODES:
                self.mode = data["mode"]
            model = data.get("model")
            if isinstance(model, str) and model in self.models:
                self.model = model
            self.save_settings()
            return self.state()
        if action == "autostart":
            webui.set_autostart(data.get("enabled") is True)
            return self.state()
        if action == "logs-folder":
            from diagnostics import log_directory
            folder = log_directory()
            folder.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["xdg-open", str(folder)], start_new_session=True)
            return self.state()
        if action in ("models-folder", "import-folder"):
            folder = DATA / ("designs" if action == "models-folder" else "Модели")
            folder.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["xdg-open", str(folder)], start_new_session=True)
            return self.state()
        if action == "hide":
            return self.state()
        if action == "quit":
            GLib.idle_add(Gtk.main_quit)
        elif action == "desktop-options":
            if 'visible' in data: self.visible = data['visible'] is not False
            if 'locked' in data: self.locked = data['locked'] is True
            if 'gameMode' in data: self.game_mode = data['gameMode'] is True
            if 'opacity' in data: self.opacity = min(100, max(10, int(data['opacity'])))
            if 'scale' in data: self.scale = min(200, max(50, int(data['scale'])))
            self.save_settings()
            for pet in self.pets.values():
                pet["surface"].options()
        elif action == "leave":
            self.disconnect()
        elif action == "invite" and self.client:
            return {"invite": self.code if self.mode == MODES[0] else f"{self.address}   Код: {self.code}"}
        elif not self.busy:
            model = data.get("model")
            if action == "pet-load":
                return self.read_pet(self.get_model(model))
            if action == "layers":
                path = self.get_model(model)
                return {"layers": []} if read_document(path) else self.read_layers(path)
            if action == "save":
                path = self.get_model(model)
                if read_document(path):
                    raise ValueError("Откройте этого питомца в Конструкторе.")
                self.write_layers(path, data.get("layers"))
            if action == "pick":
                self.choose_live2d()
            if action == "preview":
                path = self.get_model(model)
                if path not in self.preview_cache:
                    document = read_document(path)
                    if document:
                        image = LayerState(document).render(load_images(path, document), (400, 320), 0)
                    else:
                        image = self.live_model(path, (400, 320)).image("idle", (0, 0))
                    self.preview_cache[path] = png_uri(image)
                return {"image": self.preview_cache[path]}
            if action == "pet-save":
                self.write_pet(data.get("name"), data.get("layers"), data.get("afk"))
            if action in ("host", "join", "resume"):
                request = self.saved if action == "resume" else data
                self.start_room(action != "join", request)
        return self.state()

    def choose_live2d(self):
        if not self.live_available:
            raise ValueError("Установите дополнение Live2D по инструкции в README.")
        dialog = Gtk.FileChooserDialog(title="Импорт Live2D", action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Импорт", Gtk.ResponseType.OK)
        model_filter = Gtk.FileFilter()
        model_filter.set_name("Live2D (*.model3.json)")
        model_filter.add_pattern("*.model3.json")
        dialog.add_filter(model_filter)
        try:
            if dialog.run() == Gtk.ResponseType.OK:
                path = Path(dialog.get_filename())
                self.select_model(path)
                imports = read_json(DATA/"imports.json", [])
                save_json(DATA/"imports.json", sorted({*imports, str(path)}))
        finally:
            dialog.destroy()

    def live_model(self, path, size):
        if not self.live_available:
            return None
        if self.live is None:
            from live2d_backend import Live2D
            self.live = Live2D()
        return self.live.model(path, size)

    def start_room(self, hosting, data):
        mode, nick = data.get("mode"), data.get("nick", "")
        if mode not in MODES or not isinstance(nick, str) or not nick.strip() or len(nick) > 48:
            raise ValueError("Укажите имя и тип комнаты.")
        self.model = data.get("model") if data.get("model") in self.models else self.model
        path = self.models[self.model]
        self.effects = (read_document(path) or {}).get("layers", [])
        self.toggle_mask = sum(1 << i for i, layer in enumerate(self.effects) if layer["mode"] == "toggle")
        self.toggle_state = 0
        key = self.identities[path]
        self.mode, self.nick = mode, nick
        self.address, self.code = str(data.get("address", "")), str(data.get("code", ""))
        self.save_settings()
        self.busy = True
        self.generation += 1
        generation = self.generation
        self.status = "Подключение…"
        event("room_connect_requested", transport="internet" if mode == MODES[0] else "lan", host=hosting)
        count = self.count
        address, code = self.address, self.code

        def connect():
            relay = None
            try:
                if mode == MODES[0]:
                    from internet_room import InternetClient
                    client = InternetClient(nick, key, invite=None if hosting else code, host_credentials=data.get("credentials"), count=count)
                elif hosting:
                    relay = Relay(port=data.get("port", 0), code=data.get("relay_code"))
                    client = Client("127.0.0.1", relay.port, relay.code, nick, key, count=count)
                else:
                    host, port = address.rsplit(":", 1)
                    client = Client(host, int(port), code, nick, key, count=count)
                self.start_results.put((generation, client, relay, hosting, key, path, ""))
            except Exception as error:
                event("room_connect_error", **error_details(error))
                if relay:
                    relay.close()
                self.start_results.put((generation, None, None, hosting, key, path, str(error)))
        threading.Thread(target=connect, daemon=True).start()

    def follow_hyprland(self):
        from hyprland import Cursor
        cursor = Cursor()
        while not self.stop.wait(.05):
            position = cursor.position()
            if position is not None:
                try:
                    self.cursor_inbox.get_nowait()
                except queue.Empty:
                    pass
                self.cursor_inbox.put_nowait(position)

    def disconnect(self, requested=True):
        if self.client or self.relay:
            event("room_disconnected", requested=requested)
        self.generation += 1
        self.busy = False
        for connection in (self.share, self.client, self.relay):
            if connection:
                connection.close()
        self.share = self.client = self.relay = None
        for pet in self.pets.values():
            pet["surface"].window.destroy()
        self.pets.clear()
        save_json(DATA/"count.json", self.count)
        self.status = "Вне комнаты."

    def tick_logged(self):
        try:
            return self.tick()
        except Exception as error:
            event("room_runtime_error", **error_details(error))
            raise

    def tick(self):
        release = self.updates.poll()
        if release:
            self.offer_update(release)
        for _ in range(24):
            try:
                message, reply = self.actions.get_nowait()
            except queue.Empty:
                break
            try:
                reply.put_nowait(self.dispatch(message))
            except (ValueError, OSError, TypeError, KeyError) as error:
                reply.put_nowait({"error": str(error)})
        while not self.start_results.empty():
            generation, client, relay, hosting, key, path, error = self.start_results.get_nowait()
            if generation != self.generation:
                for connection in (client, relay):
                    if connection:
                        connection.close()
                continue
            if error:
                self.busy = False
                self.status = error
                continue
            self.client, self.relay = client, relay
            self.last_sent = None
            self.share = ModelShare(client, key, path, DATA/"received")
            self.code = relay.code if relay else getattr(client, "invite", self.code)
            if relay:
                self.address = lan_address(relay.port)
            self.save_settings()
            self.status = "Комната открыта."
            if hosting:
                self.saved = dict(mode=self.mode, nick=self.nick, model=self.model)
                if relay:
                    self.saved.update(port=relay.port, relay_code=relay.code)
                else:
                    self.saved["credentials"] = client.host_credentials
                save_json(DATA/"room.json", self.saved)
        now = time.monotonic()
        try:
            self.cursor = self.cursor_inbox.get_nowait()
        except queue.Empty:
            pass
        for _ in range(64):
            try:
                kind, code, pose = self.inputs.get_nowait()
            except queue.Empty:
                break
            if kind == "notice":
                self.status = code
            elif self.client:
                effects = sum(1 << i for i, layer in enumerate(self.effects) if matching(layer, kind, code))
                self.toggle_state ^= effects & self.toggle_mask
                self.client.tap(pose, effects, self.toggle_state)
                self.count = min(2**53-1, self.count + 1)
                self.dirty = True
        if self.client:
            if self.cursor != self.last_sent:
                self.client.move(*self.cursor)
                self.last_sent = self.cursor
            while not self.client.events.empty():
                kind, players = self.client.events.get_nowait()
                if kind == "error":
                    event("room_network_error")
                    self.disconnect(requested=False)
                    self.status = str(players)
                    break
                if kind == "state":
                    self.update_pets(players, now)
        if self.share:
            while not self.share.events.empty():
                kind, (key, value) = self.share.events.get_nowait()
                if kind == "ready":
                    self.by_key[key] = value
                    self.status = "Модель друга загружена."
                elif kind in ("retry", "error"):
                    self.status = str(value)
        for pet in self.pets.values():
            self.draw_pet(pet, now)
        if getattr(self, "dirty", False) and now >= getattr(self, "save_at", 0):
            save_json(DATA/"count.json", self.count)
            self.dirty = False
            self.save_at = now + 1
        return GLib.SOURCE_CONTINUE

    def offer_update(self, release):
        dialog = Gtk.MessageDialog(transient_for=self.settings_window, modal=False,
                                   message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.YES_NO,
                                   text='Доступно обновление BongoParty')
        dialog.format_secondary_text(f'Доступна версия {release}. Открыть страницу загрузки?')
        def response(window, result):
            window.destroy()
            if result == Gtk.ResponseType.YES:
                from update_check import RELEASES
                webui.webbrowser.open(RELEASES)
        dialog.connect('response', response)
        dialog.show_all()

    def update_pets(self, players, now):
        for uid in self.pets.keys() - {player["id"] for player in players}:
            self.pets.pop(uid)["surface"].window.destroy()
        for player in players:
            uid = player["id"]
            if uid not in self.pets:
                slot = next(i for i in range(ROOM_LIMIT) if i not in {p["slot"] for p in self.pets.values()})
                base_key = preferences.position_key(player, self.client.id)
                key = base_key
                used_keys = {p["surface"].position_key for p in self.pets.values()}
                suffix = 2
                while key in used_keys:
                    key = f"{base_key}-{suffix}"
                    suffix += 1
                self.pets[uid] = dict(slot=slot, surface=Surface(self, slot, key), path=None)
            pet = self.pets[uid]
            if pet.get("count") != player["count"]:
                if "count" in pet:
                    pet["press_until"] = now + .16
                    if pet.get("anim"): pet["anim"].activity(now)
                mask = player.get("effects", 0)
                if pet.get("anim") and type(mask) is int and 0 <= mask < 2**32:
                    pet["anim"].activate(mask, now)
            if pet.get("player", {}).get("cursor") != player.get("cursor"):
                pet["move_until"] = now + .3
                if pet.get("anim"): pet["anim"].activity(now)
            pet.update(player=player, count=player["count"])
            if player["model"] not in self.by_key:
                self.share.want(uid, player["model"])

    def draw_pet(self, pet, now):
        if not self.visible:
            return
        player = pet["player"]
        path = self.by_key.get(player["model"])
        size = tuple(round(n * self.scale / 100) for n in SIZE)
        if path != pet["path"]:
            pet["path"] = path
            pet["live"] = None
            try:
                document = read_document(path)
                pet["anim"] = LayerState(document, now) if document else None
                pet["images"] = load_images(path, document) if document else None
                if path and not document:
                    pet["live"] = self.live_model(path, size)
            except (OSError, ValueError, TypeError, RuntimeError) as error:
                pet["anim"] = None
                self.status = f"Не удалось отобразить модель: {error}"
        surface = pet["surface"]
        surface.update_chat(player.get('chat', []), now)
        surface.label.set_text(f'{player["nick"]}  ·  {player["count"]}')
        cursor = player.get("cursor", self.cursor)
        if pet.get("anim"):
            pet["anim"].set_toggles(player.get("toggles", 0))
            surface.draw(pet["anim"].render(pet["images"], size, now, cursor))
        elif pet.get("live"):
            live = pet["live"]
            if live.size != size:
                live.resize(path, size)
            surface.draw(live.image(player["pose"], cursor, now < pet.get("press_until", 0),
                                    now < pet.get("move_until", 0)))
        else:
            surface.draw(Image.new("RGBA", size))

    def close(self):
        self.stop.set()
        if self.settings_window is not None:
            self.settings_window.destroy()
            self.settings_window = None
        self.disconnect()
        self.server.shutdown()
        self.server.server_close()
        if self.tray:
            self.tray.close()
        if self.live:
            self.live.close()


def main():
    GLib.set_prgname("bongoparty")
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-window", "--no-browser", dest="no_browser", action="store_true")
    parser.add_argument("--input-device", action="append", default=[], metavar="/dev/input/eventN")
    options = parser.parse_args()
    if not GtkLayerShell.is_supported():
        parser.exit(1, "BongoParty требует Wayland с layer-shell (Hyprland, Sway).\n")
    try:
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        message = ("Для окна BongoParty нужен WebKitGTK 4.1. Установите webkit2gtk-4.1 "
                   "на Arch Linux или gir1.2-webkit2-4.1 на Debian и Ubuntu.")
        if not options.no_browser:
            dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR,
                                       buttons=Gtk.ButtonsType.CLOSE, text=message)
            dialog.run()
            dialog.destroy()
        parser.exit(1, message + "\n")
    css = Gtk.CssProvider()
    css.load_from_data(b"window { background-color: transparent; } .pet-badge, .chat-bubble { background: #fcf5e6; border-radius: 14px; color: #82583e; padding: 5px 12px; font-weight: bold; } .chat-bubble { min-width: 180px; min-height: 36px; }")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    party = Party(options)
    print(party.url, flush=True)
    try:
        Gtk.main()
    finally:
        party.close()


if __name__ == "__main__":
    main()
