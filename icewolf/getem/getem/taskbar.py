"""Taskbar identity of the Getem window.

The window belongs to pythonw.exe. Without these properties Windows pins it as "Python" with the Python
icon and would relaunch pythonw.exe. The relaunch properties tell the shell to pin Getem.exe instead,
with Getem's name and icon (documented for exactly this case: apps hosted by another process).
"""
import ctypes
from ctypes import POINTER, WINFUNCTYPE, byref, c_ubyte, c_ulong, c_ushort, c_void_p, c_wchar_p, cast
from ctypes.wintypes import HWND
import os
from pathlib import Path
import sys

APP_ID = "Getem.App"


class GUID(ctypes.Structure):
    _fields_ = [("data1", c_ulong), ("data2", c_ushort), ("data3", c_ushort), ("data4", c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(c_wchar_p(text), byref(self))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_ulong)]


class PROPVARIANT(ctypes.Structure):
    # Nur der Fall VT_LPWSTR wird gebraucht; die Größe entspricht der echten PROPVARIANT (24 Byte auf x64).
    _fields_ = [("vt", c_ushort), ("reserved", c_ushort * 3), ("value", c_wchar_p), ("padding", c_void_p)]


VT_LPWSTR = 31
IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
APP_USER_MODEL = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
# Eigenschaften aus propkey.h: System.AppUserModel.*
ID, RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME = 5, 2, 3, 4


def relaunch_command(root):
    """Getem.exe that should start a pinned Getem: the single file if it started us, else the launcher."""
    launcher = os.environ.get("GETEM_LAUNCHER") or str(Path(root) / "Getem.exe")
    return f'"{launcher}"' if Path(launcher).is_file() else None


def _store(hwnd):
    store = c_void_p()
    ctypes.oledll.shell32.SHGetPropertyStoreForWindow(HWND(hwnd), byref(GUID(IID_PROPERTY_STORE)), byref(store))
    table = cast(store, POINTER(POINTER(c_void_p)))[0]
    method = lambda index, *types: WINFUNCTYPE(ctypes.HRESULT, c_void_p, *types)(table[index])
    return store, table, method


def set_identity(hwnd, root):
    """Pin and group the window as Getem. Returns False when there is no Getem.exe (development start)."""
    command = relaunch_command(root)
    if not command:
        return False
    values = {RELAUNCH_COMMAND: command, RELAUNCH_NAME: "Getem",
              RELAUNCH_ICON: str(Path(root) / "ui" / "getem.ico"), ID: APP_ID}
    store, table, method = _store(hwnd)
    try:
        set_value = method(6, POINTER(PROPERTYKEY), POINTER(PROPVARIANT))
        # Die Kennung zuletzt: Windows liest die Relaunch-Angaben, sobald sich die Kennung ändert.
        for pid, text in values.items():
            set_value(store, byref(PROPERTYKEY(GUID(APP_USER_MODEL), pid)), byref(PROPVARIANT(VT_LPWSTR, value=text)))
        method(7)(store)
    finally:
        WINFUNCTYPE(c_ulong, c_void_p)(table[2])(store)
    return True


def read_identity(hwnd):
    """The window's taskbar properties, for tests and diagnosis."""
    store, table, method = _store(hwnd)
    get_value = method(5, POINTER(PROPERTYKEY), POINTER(PROPVARIANT))
    result = {}
    try:
        for name, pid in (("id", ID), ("command", RELAUNCH_COMMAND), ("icon", RELAUNCH_ICON), ("name", RELAUNCH_NAME)):
            value = PROPVARIANT()
            get_value(store, byref(PROPERTYKEY(GUID(APP_USER_MODEL), pid)), byref(value))
            result[name] = value.value if value.vt == VT_LPWSTR else None
            ctypes.oledll.ole32.PropVariantClear(byref(value))
    finally:
        WINFUNCTYPE(c_ulong, c_void_p)(table[2])(store)
    return result


def apply_to(window, root):
    """Called when the pywebview window is shown; failures only end up in the log."""
    try:
        # pywebview meldet "shown" in einem eigenen Thread; COM muss dort erst eingerichtet sein.
        ctypes.windll.ole32.CoInitialize(None)
        handle = window.native.Handle
        hwnd = handle.ToInt64() if hasattr(handle, "ToInt64") else int(handle)
        set_identity(hwnd, root)
    except Exception as error:  # noqa: BLE001 – das Fenster soll trotzdem laufen
        print(f"Taskbar identity not set: {error}", file=sys.stderr)
