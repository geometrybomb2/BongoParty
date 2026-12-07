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
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
</interface></node>"""


class Tray:
    def __init__(self, icon, activate):
        from PIL import Image
        self.activate = activate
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
        }
        self.path = "/StatusNotifierItem"
        self.object_id = self.bus.register_object(self.path, self.info.interfaces[0], self.call, self.get, None)
        self.watcher = Gio.bus_watch_name_on_connection(self.bus, "org.kde.StatusNotifierWatcher",
            Gio.BusNameWatcherFlags.NONE, self.register, self.unregister)

    def call(self, bus, sender, path, interface, method, parameters, invocation):
        invocation.return_value(None)
        self.activate()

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
