"""StatusNotifierItem for Waybar and other Linux tray hosts."""
from gi.repository import Gio, GLib

XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
</interface></node>"""

MENU_XML = """<node><interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>"""


class Tray:
    def __init__(self, icon, activate, reset_positions):
        from PIL import Image
        self.activate = activate
        self.reset_positions = reset_positions
        self.available = False
        self.info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        image = Image.open(icon).convert("RGBA")
        rgba = image.tobytes()
        argb = bytes(component for i in range(0, len(rgba), 4) for component in (rgba[i+3], *rgba[i:i+3]))
        self.properties = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "BongoParty"),
            "Title": GLib.Variant("s", "BongoParty"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", ""),
            "IconPixmap": GLib.Variant("a(iiay)", [(image.width, image.height, argb)]),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", "/MenuBar"),
        }
        self.path = "/StatusNotifierItem"
        self.object_id = self.bus.register_object(self.path, self.info.interfaces[0], self.call, self.get, None)
        self.menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML)
        self.menu_id = self.bus.register_object("/MenuBar", self.menu_info.interfaces[0], self.menu_call, self.menu_get, None)
        self.watcher = Gio.bus_watch_name_on_connection(self.bus, "org.kde.StatusNotifierWatcher",
            Gio.BusNameWatcherFlags.NONE, self.register, self.unregister)

    def call(self, bus, sender, path, interface, method, parameters, invocation):
        invocation.return_value(None)
        if method in ("Activate", "SecondaryActivate"):
            self.activate()

    def menu_get(self, bus, sender, path, interface, name):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(name)

    def menu_call(self, bus, sender, path, interface, method, parameters, invocation):
        items = {1: "Настройки", 2: "Сбросить положение всех питомцев"}
        def props(item):
            return {"label": GLib.Variant("s", items[item]), "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True)}
        if method == "GetLayout":
            children = [GLib.Variant("(ia{sv}av)", (item, props(item), [])) for item in items]
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (1, (0, {"children-display": GLib.Variant("s", "submenu")}, children))))
        elif method == "GetGroupProperties":
            ids, _ = parameters.unpack()
            invocation.return_value(GLib.Variant("(a(ia{sv}))", ([(i, props(i)) for i in ids if i in items],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "Event":
            item, event, _, _ = parameters.unpack()
            invocation.return_value(None)
            if event == "clicked":
                if item == 1:
                    self.activate()
                elif item == 2:
                    self.reset_positions()

    def get(self, bus, sender, path, interface, name):
        return self.properties.get(name)

    def register(self, bus, name, owner):
        bus.call(name, "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                 "RegisterStatusNotifierItem", GLib.Variant("(s)", (self.path,)),
                 None, Gio.DBusCallFlags.NONE, 1500, None, self.registered, None)

    def registered(self, bus, result, _data):
        try:
            bus.call_finish(result)
            self.available = True
        except GLib.Error:
            self.available = False

    def unregister(self, _bus, _name):
        self.available = False

    def close(self):
        Gio.bus_unwatch_name(self.watcher)
        self.bus.unregister_object(self.object_id)
        self.bus.unregister_object(self.menu_id)
