"""Copilot keyboard shortcuts, active only in the foreground X4 window."""

import ctypes
from ctypes import wintypes
import ntpath
import queue
import threading
import time


PIPE = r"\\.\pipe\x4_copilot_hide"
VK_RETURN = 0x0D
VK_ADD = 0x6B
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
LLKHF_EXTENDED = 0x01
KEY_DOWN = (0x0100, 0x0104)
KEY_UP = (0x0101, 0x0105)


class HideShortcut:
    """Consume only the requested combination, once per physical key press."""

    def __init__(self):
        self.held = False

    def handle(self, vk, flags, message, *, modifiers, foreground, connected, trigger):
        if vk != VK_RETURN or not flags & LLKHF_EXTENDED:
            return False
        if message in KEY_UP:
            consumed = self.held
            self.held = False
            return consumed
        if message not in KEY_DOWN:
            return False
        if self.held:
            return True
        if connected() and modifiers() and foreground():
            self.held = True
            trigger()
            return True
        return False


class VoiceShortcut:
    """Keep the press and release of the physical NumPad Plus key paired."""

    def __init__(self):
        self.held = False

    def handle(self, vk, message, *, modifiers, foreground, connected, trigger):
        if vk != VK_ADD:
            return False
        if message in KEY_UP:
            if not self.held:
                return False
            self.held = False
            if connected():
                trigger(b"VOICE_UP")
            return True
        if message not in KEY_DOWN:
            return False
        if self.held:
            return True
        if connected() and modifiers() and foreground():
            self.held = True
            trigger(b"VOICE_DOWN")
            return True
        return False


def keyboard_worker(stop, connected, requested):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class KeyboardData(ctypes.Structure):
        _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HANDLE
    user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                   ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def modifier_pressed():
        return (bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                and not (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000 or user32.GetAsyncKeyState(VK_MENU) & 0x8000))

    def no_modifiers():
        return not any(user32.GetAsyncKeyState(key) & 0x8000 for key in (VK_CONTROL, VK_SHIFT, VK_MENU))

    def foreground_x4():
        window = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        if not window or not user32.GetWindowThreadProcessId(window, ctypes.byref(pid)):
            return False
        process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return False
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(path))
            return (bool(kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)))
                    and ntpath.basename(path.value).casefold() == "x4.exe")
        finally:
            kernel32.CloseHandle(process)

    shortcut = HideShortcut()
    voice = VoiceShortcut()

    @callback_type
    def on_key(code, message, param):
        if code >= 0:
            data = ctypes.cast(param, ctypes.POINTER(KeyboardData)).contents
            if shortcut.handle(data.vk, data.flags, message, modifiers=modifier_pressed,
                               foreground=foreground_x4, connected=connected.is_set,
                               trigger=lambda: requested.put(b"HIDE")):
                return 1
            if voice.handle(data.vk, message, modifiers=no_modifiers, foreground=foreground_x4,
                            connected=connected.is_set, trigger=requested.put):
                return 1
        return user32.CallNextHookEx(None, code, message, param)

    # The low-level keyboard hook runs in this Python process. The callback
    # never records other keys and passes them straight through to Windows.
    hook = user32.SetWindowsHookExW(13, on_key, kernel32.GetModuleHandleW(None), 0)
    if not hook:
        print(f"Copilot keyboard shortcuts unavailable (Windows error {ctypes.get_last_error()}).", flush=True)
        return
    print("Copilot keyboard shortcuts: Ctrl+NumPad Enter to hide, hold NumPad + to speak (X4 only).", flush=True)
    try:
        message = wintypes.MSG()
        while not stop.is_set():
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
            stop.wait(0.01)
    finally:
        user32.UnhookWindowsHookEx(hook)


def pipe_worker(stop, connected, requested):
    import pywintypes
    import win32file
    import win32pipe

    while not stop.is_set():
        try:
            handle = win32pipe.CreateNamedPipe(
                PIPE, win32pipe.PIPE_ACCESS_DUPLEX | 0x00080000,
                win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT | win32pipe.PIPE_REJECT_REMOTE_CLIENTS,
                1, 2048, 2048, 0, None,
            )
        except pywintypes.error as exc:
            print(f"Copilot hide pipe unavailable ({exc.winerror}).", flush=True)
            return
        try:
            try:
                win32pipe.ConnectNamedPipe(handle, None)
            except pywintypes.error as exc:
                if exc.winerror != 535:
                    raise
            # A reloaded game UI can leave its old client handle alive. Never
            # block on writes to that handle, and require a heartbeat reply.
            win32pipe.SetNamedPipeHandleState(
                handle, win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_NOWAIT, None, None
            )
            while True:
                try:
                    requested.get_nowait()
                except queue.Empty:
                    break
            win32file.WriteFile(handle, b"READY")
            last_ack = time.monotonic()
            next_ping = last_ack + 2
            while not stop.is_set():
                _, available, _ = win32pipe.PeekNamedPipe(handle, 0)
                if available:
                    _, response = win32file.ReadFile(handle, 2048)
                    if response == b"garbage_collected":
                        break
                    if response == b"ACK":
                        last_ack = time.monotonic()
                        if not connected.is_set():
                            connected.set()
                            print("Copilot hide shortcut connected.", flush=True)
                now = time.monotonic()
                if now - last_ack >= 12:
                    print("Copilot shortcut heartbeat timed out. Reconnecting.", flush=True)
                    break
                if now >= next_ping:
                    _, written = win32file.WriteFile(handle, b"PING")
                    if written != 4:
                        break
                    next_ping = now + 2
                try:
                    command = requested.get(timeout=0.1)
                except queue.Empty:
                    continue
                if not stop.is_set():
                    _, written = win32file.WriteFile(handle, command)
                    if written != len(command):
                        break
        except pywintypes.error:
            pass  # The game or UI can reconnect after closing its side.
        finally:
            if connected.is_set():
                print("Copilot hide shortcut disconnected. Waiting for X4 again.", flush=True)
            connected.clear()
            try:
                win32pipe.DisconnectNamedPipe(handle)
            except pywintypes.error:
                pass
            handle.Close()


def start_hotkey(stop):
    connected = threading.Event()
    requested = queue.SimpleQueue()
    for worker in (pipe_worker, keyboard_worker):
        threading.Thread(target=worker, args=(stop, connected, requested), daemon=True,
                         name=f"copilot-{worker.__name__}").start()
    return requested.put
