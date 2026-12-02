"""Windows current-user credential protection and single-instance activation."""

import ctypes as C
from ctypes import wintypes as W
import json
import os

from ..windowing.layout import PLAYER_TITLE


class Blob(C.Structure):
    _fields_ = [("length", W.DWORD), ("data", C.c_void_p)]


def protect(data, decrypt=False):
    kernel = C.WinDLL("kernel32")
    system = C.WinDLL("crypt32", use_last_error=True)
    raw = C.create_string_buffer(data)
    source, result = Blob(len(data), C.cast(raw, C.c_void_p)), Blob()
    fn = system.CryptUnprotectData if decrypt else system.CryptProtectData
    fn.argtypes = [C.POINTER(Blob), C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p,
                   W.DWORD, C.POINTER(Blob)]
    fn.restype = W.BOOL
    kernel.LocalFree.argtypes = [C.c_void_p]
    kernel.LocalFree.restype = C.c_void_p
    if not fn(C.byref(source), None, None, None, None, 1, C.byref(result)):
        raise C.WinError(C.get_last_error())
    try:
        return C.string_at(result.data, result.length)
    finally:
        kernel.LocalFree(result.data)


def load(path):
    try:
        return json.loads(protect(path.read_bytes(), decrypt=True))
    except FileNotFoundError:
        return None


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_bytes(protect(json.dumps(data).encode()))
    os.replace(temp, path)


def existing_instance():
    kernel = C.WinDLL("kernel32", use_last_error=True)
    mutex = kernel.CreateMutexW
    mutex.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
    mutex.restype = W.HANDLE
    handle = mutex(None, False, "Local\\MusicPanelTS6Application")
    if not handle:
        raise C.WinError(C.get_last_error())
    already_running = C.get_last_error() == 183
    if already_running:
        user = C.WinDLL("user32")
        user.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
        user.FindWindowW.restype = W.HWND
        user.ShowWindow.argtypes = [W.HWND, C.c_int]
        user.SetForegroundWindow.argtypes = [W.HWND]
        window = user.FindWindowW(None, PLAYER_TITLE) or user.FindWindowW(None, "MusicPanel")
        if window:
            user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
    return handle, already_running
