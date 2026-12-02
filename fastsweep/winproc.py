"""Couche Win32 mince pour les fenêtres et les processus (reprise de CloseAllPython, en ctypes pur).

Thin Win32 layer for windows and processes (taken from CloseAllPython, in pure ctypes).

Tout accès au système pour la page « Applications ouvertes » passe par ce module, que les tests remplacent par un
faux Windows. Les DLL sont chargées depuis System32 uniquement (``system_dll``), et chargées à la première
utilisation : le module s'importe hors Windows.
Every system access for the "Open applications" page goes through this module, which the tests replace with a fake
Windows. DLLs are loaded from System32 only (``system_dll``), on first use: the module imports outside Windows.
"""
from __future__ import annotations

import ctypes
import ntpath
import os
import subprocess
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache

from .system import is_admin, system_directory, system_dll

# Droits d'accès et codes d'erreur. / Access rights and error codes.
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0, WAIT_TIMEOUT = 0x0, 0x102
ERROR_ACCESS_DENIED = 5
ERROR_INVALID_PARAMETER = 87
ERROR_INSUFFICIENT_BUFFER = 122
TH32CS_SNAPPROCESS = 0x00000002

WM_CLOSE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
GW_OWNER = 4
DWMWA_CLOAKED = 14
UWP_FRAME_HOST = "applicationframehost.exe"
UWP_CORE_WINDOW = "Windows.UI.Core.CoreWindow"

__all__ = ["is_admin"]  # réexporté pour le faux Windows des tests / re-exported for the tests' fake Windows


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _proto(func, restype, *argtypes):
    func.restype = restype
    func.argtypes = list(argtypes)
    return func


@lru_cache(maxsize=None)
def _kernel32():
    k = system_dll("kernel32", use_last_error=True)
    _proto(k.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _proto(k.CloseHandle, wintypes.BOOL, wintypes.HANDLE)
    _proto(k.TerminateProcess, wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
    _proto(k.WaitForSingleObject, wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD)
    _proto(k.GetProcessTimes, wintypes.BOOL, wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
    _proto(k.QueryFullProcessImageNameW, wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
           ctypes.POINTER(wintypes.DWORD))
    _proto(k.CreateToolhelp32Snapshot, wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)
    _proto(k.Process32FirstW, wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    _proto(k.Process32NextW, wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    _proto(k.ProcessIdToSessionId, wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    return k


WNDENUMPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


@lru_cache(maxsize=None)
def _user32():
    u = system_dll("user32", use_last_error=True)
    _proto(u.EnumWindows, wintypes.BOOL, WNDENUMPROC, wintypes.LPARAM)
    _proto(u.EnumChildWindows, wintypes.BOOL, wintypes.HWND, WNDENUMPROC, wintypes.LPARAM)
    _proto(u.InternalGetWindowText, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _proto(u.IsWindowVisible, wintypes.BOOL, wintypes.HWND)
    _proto(u.GetClassNameW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _proto(u.GetWindowThreadProcessId, wintypes.DWORD, wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _proto(u.GetWindowLongW, ctypes.c_long, wintypes.HWND, ctypes.c_int)
    _proto(u.GetWindow, wintypes.HWND, wintypes.HWND, wintypes.UINT)
    _proto(u.PostMessageW, wintypes.BOOL, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _proto(u.RegisterHotKey, wintypes.BOOL, wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    _proto(u.UnregisterHotKey, wintypes.BOOL, wintypes.HWND, ctypes.c_int)
    return u


def _last_error() -> OSError:
    return ctypes.WinError(ctypes.get_last_error())


# --- Processus / Processes ---------------------------------------------------------------------------------------

def open_process(pid: int, access: int):
    """Poignée du processus, ou OSError (winerror 5 = refusé, 87 = processus absent).

    Process handle, or OSError (winerror 5 = denied, 87 = no such process).
    """
    handle = _kernel32().OpenProcess(access, False, pid)
    if not handle:
        raise _last_error()
    return handle


def close_handle(handle) -> None:
    if handle:
        _kernel32().CloseHandle(handle)


def image_path(handle) -> str:
    # Presque tous les chemins tiennent en 1 024 caractères ; les chemins longs ont un second essai.
    # Almost every path fits in 1024 characters; long paths get a second try.
    error = 0
    for length in (1024, 32768):
        size = wintypes.DWORD(length)
        buffer = ctypes.create_unicode_buffer(length)
        if _kernel32().QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value[:size.value]
        error = ctypes.get_last_error()
        if error != ERROR_INSUFFICIENT_BUFFER:
            break
    raise ctypes.WinError(error)


def creation_time(handle) -> int:
    times = [wintypes.FILETIME() for _ in range(4)]
    if not _kernel32().GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        raise _last_error()
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def wait(handle, milliseconds: int) -> bool:
    """Vrai si le processus s'est terminé, faux à l'expiration du délai. / True when the process exited, False on timeout."""
    result = _kernel32().WaitForSingleObject(handle, milliseconds)
    if result == WAIT_OBJECT_0:
        return True
    if result == WAIT_TIMEOUT:
        return False
    raise _last_error()


def terminate(handle, exit_code: int = 1) -> None:
    if not _kernel32().TerminateProcess(handle, exit_code):
        raise _last_error()


def process_info(pid: int) -> tuple[str | None, int]:
    """(chemin de l'exécutable ou None, heure de création ou 0), avec l'accès le plus restreint.

    (executable path or None, creation time or 0), with the least privileged access.
    """
    try:
        handle = open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION)
    except OSError:
        return None, 0
    try:
        try:
            path = image_path(handle)
        except OSError:
            path = None
        try:
            created = creation_time(handle)
        except OSError:
            created = 0
        return path, created
    finally:
        close_handle(handle)


def process_table() -> dict[int, tuple[int, str]]:
    """{pid: (pid du parent, nom de l'exécutable)} pour chaque processus. / {pid: (parent pid, exe name)} for each process."""
    table: dict[int, tuple[int, str]] = {}
    k = _kernel32()
    snapshot = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return table
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            ok = k.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        close_handle(snapshot)
    return table


# --- Tous les processus et leur mémoire / Every process and its memory ------------------------------------------

SYSTEM_PROCESS_INFORMATION_CLASS = 5
STATUS_INFO_LENGTH_MISMATCH = 0xC0000004


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


class SYSTEM_PROCESS_INFORMATION(ctypes.Structure):
    """Début de l'enregistrement que NtQuerySystemInformation rend pour chaque processus (winternl.h).

    Leading part of the record NtQuerySystemInformation returns for each process (winternl.h).
    """

    _fields_ = [
        ("NextEntryOffset", wintypes.ULONG),
        ("NumberOfThreads", wintypes.ULONG),
        ("WorkingSetPrivateSize", ctypes.c_longlong),
        ("HardFaultCount", wintypes.ULONG),
        ("NumberOfThreadsHighWatermark", wintypes.ULONG),
        ("CycleTime", ctypes.c_ulonglong),
        ("CreateTime", ctypes.c_longlong),
        ("UserTime", ctypes.c_longlong),
        ("KernelTime", ctypes.c_longlong),
        ("ImageName", UNICODE_STRING),
        ("BasePriority", ctypes.c_long),
        ("UniqueProcessId", ctypes.c_void_p),
        ("InheritedFromUniqueProcessId", ctypes.c_void_p),
        ("HandleCount", wintypes.ULONG),
        ("SessionId", wintypes.ULONG),
        ("UniqueProcessKey", ctypes.c_size_t),
        ("PeakVirtualSize", ctypes.c_size_t),
        ("VirtualSize", ctypes.c_size_t),
        ("PageFaultCount", wintypes.ULONG),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
    ]


@dataclass(frozen=True)
class SystemProcess:
    pid: int
    ppid: int
    name: str  # nom de l'image (« OneDrive.exe ») ; vide pour le processus inactif / image name; empty for the idle process
    created: int  # même valeur FILETIME que creation_time() / same FILETIME value as creation_time()
    private_memory: int  # jeu de travail privé en octets (colonne « Mémoire » du Gestionnaire des tâches) / private working set
    session: int = 0


@lru_cache(maxsize=None)
def _ntdll():
    n = system_dll("ntdll")
    _proto(n.NtQuerySystemInformation, ctypes.c_ulong, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
           ctypes.POINTER(wintypes.ULONG))
    return n


def system_processes() -> list[SystemProcess]:
    """Tous les processus et leur mémoire, lus d'un seul appel qui n'ouvre aucun processus.

    Every process and its memory, read in one call that opens no process.
    Couvre donc aussi les services et les processus des autres utilisateurs, même sans droits administrateur.
    So it also covers services and other users' processes, even without administrator rights.
    """
    size = 512 * 1024
    for _ in range(8):  # la liste peut grandir entre la mesure et la lecture / the list can grow in between
        buffer = ctypes.create_string_buffer(size)
        needed = wintypes.ULONG(0)
        status = _ntdll().NtQuerySystemInformation(SYSTEM_PROCESS_INFORMATION_CLASS, buffer, size, ctypes.byref(needed))
        if status == STATUS_INFO_LENGTH_MISMATCH:
            size = max(size * 2, needed.value + 64 * 1024)
            continue
        if status:
            raise OSError(f"NtQuerySystemInformation failed (status 0x{status:08X})")
        break
    else:
        raise OSError("the process list keeps growing")
    found, offset = [], 0
    while True:
        info = SYSTEM_PROCESS_INFORMATION.from_buffer(buffer, offset)
        image = info.ImageName
        name = ctypes.wstring_at(image.Buffer, image.Length // 2) if image.Buffer and image.Length else ""
        found.append(SystemProcess(info.UniqueProcessId or 0, info.InheritedFromUniqueProcessId or 0, name,
                                   info.CreateTime, max(0, info.WorkingSetPrivateSize), info.SessionId))
        if not info.NextEntryOffset:
            return found
        offset += info.NextEntryOffset


PROCESS_COMMAND_LINE_INFORMATION = 60  # Windows 8.1 et plus récent / Windows 8.1 and later
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000


@lru_cache(maxsize=None)
def _ntdll_process():
    n = _ntdll()
    _proto(n.NtQueryInformationProcess, ctypes.c_ulong, wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
           ctypes.POINTER(wintypes.ULONG))
    return n


@lru_cache(maxsize=None)
def _advapi32():
    a = system_dll("advapi32", use_last_error=True)
    _proto(a.OpenProcessToken, wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    _proto(a.GetTokenInformation, wintypes.BOOL, wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
           ctypes.POINTER(wintypes.DWORD))
    return a


def command_line(pid: int) -> str | None:
    """Ligne de commande complète d'un processus (exécutable et arguments), None si Windows la refuse.

    A process's full command line (executable and arguments), None if Windows refuses it.
    """
    try:
        handle = open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION)
    except OSError:
        return None
    try:
        size = 4096
        for _ in range(4):
            buffer = ctypes.create_string_buffer(size)
            needed = wintypes.ULONG(0)
            status = _ntdll_process().NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, buffer, size,
                                                                 ctypes.byref(needed))
            if status == STATUS_INFO_LENGTH_MISMATCH:
                size = max(size * 2, needed.value)
                continue
            if status:
                return None
            text = UNICODE_STRING.from_buffer(buffer)
            return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer and text.Length else None
        return None
    finally:
        close_handle(handle)


def is_elevated(pid: int) -> bool | None:
    """Le processus tourne-t-il en administrateur ? None si on ne peut pas le savoir.

    Does the process run as administrator? None if it cannot be told.
    """
    try:
        handle = open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION)
    except OSError:
        return None
    try:
        token = wintypes.HANDLE()
        if not _advapi32().OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            elevation, needed = wintypes.DWORD(0), wintypes.DWORD(0)
            if not _advapi32().GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(elevation),
                                                   ctypes.sizeof(elevation), ctypes.byref(needed)):
                return None
            return bool(elevation.value)
        finally:
            close_handle(token)
    finally:
        close_handle(handle)


def start_command(command: str, cwd: str | None, exe_path: str) -> None:
    """Relance un processus avec sa ligne de commande d'origine, sans console ni lien avec FastSweep.

    Starts a process again with its original command line, without a console or link to FastSweep.
    Le programme lancé est toujours ``exe_path`` (le fichier donné par Windows), jamais le premier mot de la ligne de
    commande : un processus peut réécrire sa propre ligne de commande, et un chemin à espaces sans guillemets
    (« C:\\Outils\\Mon App\\x.exe ») ferait lancer « C:\\Outils\\Mon.exe » par Windows.
    The program started is always ``exe_path`` (the file Windows reports), never the first word of the command line:
    a process can rewrite its own command line, and an unquoted path with spaces ("C:\\Tools\\My App\\x.exe") would
    make Windows start "C:\\Tools\\My.exe".
    """
    subprocess.Popen(command, executable=exe_path, cwd=cwd if cwd and os.path.isdir(cwd) else None,  # noqa: S603
                     close_fds=True, creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW)


def start_unelevated(exe_path: str) -> None:
    """Démarre un programme avec les droits normaux de l'utilisateur, même quand FastSweep est administrateur.

    Starts a program with the user's normal rights, even while FastSweep is administrator.
    L'Explorateur (non élevé) le lance à sa place ; il ne transmet aucun argument.
    File Explorer (not elevated) starts it instead; it passes no argument.
    """
    subprocess.Popen([explorer_path(), exe_path], close_fds=True)  # noqa: S603 - chemin système fixe / fixed system path


def current_pid() -> int:
    """PID de FastSweep (passe par ici pour que les tests le fixent). / FastSweep's PID (goes through here so tests can fix it)."""
    return os.getpid()


def session_of(pid: int) -> int | None:
    """Session Windows d'un processus, None si elle est illisible. / Windows session of a process, None if unreadable."""
    session = wintypes.DWORD(0)
    if not _kernel32().ProcessIdToSessionId(pid, ctypes.byref(session)):
        return None
    return session.value


def current_session() -> int:
    session = session_of(os.getpid())
    if session is None:
        raise _last_error()
    return session


def private_memory(pid: int) -> int | None:
    """Mémoire privée d'un processus en octets (comme le Gestionnaire des tâches), None si illisible.

    Private memory of a process in bytes (like the Task Manager), None if unreadable.
    """
    try:
        import psutil

        info = psutil.Process(pid).memory_info()
    except Exception:
        return None
    return int(getattr(info, "private", 0) or getattr(info, "rss", 0)) or None


def explorer_path() -> str:
    """explorer.exe du dossier Windows donné par Windows. / explorer.exe from the Windows folder as Windows reports it."""
    return ntpath.join(ntpath.dirname(system_directory()), "explorer.exe")


def start_explorer() -> None:
    """Démarre le shell Windows (bureau, barre des tâches, menu Démarrer). / Starts the Windows shell."""
    subprocess.Popen([explorer_path()], close_fds=True)  # noqa: S603 - chemin système fixe / fixed system path


def start_task_manager() -> None:
    """Ouvre le Gestionnaire des tâches de System32. / Opens the Task Manager from System32.

    Par ShellExecute (os.startfile) : son manifeste demande l'élévation pour un administrateur, que CreateProcess refuserait.
    Through ShellExecute (os.startfile): its manifest asks for elevation for an administrator, which CreateProcess would refuse.
    """
    os.startfile(ntpath.join(system_directory(), "Taskmgr.exe"))  # noqa: S606 - chemin système fixe / fixed system path


@lru_cache(maxsize=512)
def file_description(path: str) -> str:
    """FileDescription des informations de version d'un exécutable (« Visual Studio Code »), "" sinon.

    FileDescription of an executable's version information ("Visual Studio Code"), "" otherwise.
    """
    try:
        version = system_dll("version")
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, data):
            return ""
        pointer, length = ctypes.c_void_p(), wintypes.UINT()
        translations = []
        if version.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(pointer), ctypes.byref(length)) \
                and length.value >= 4:
            words = ctypes.cast(pointer, ctypes.POINTER(wintypes.WORD))
            translations = [(words[i], words[i + 1]) for i in range(0, length.value // 2 - 1, 2)]
        for language, codepage in translations + [(0x0409, 0x04B0), (0x040C, 0x04B0), (0x0409, 0x04E4)]:
            key = f"\\StringFileInfo\\{language:04x}{codepage:04x}\\FileDescription"
            if version.VerQueryValueW(data, key, ctypes.byref(pointer), ctypes.byref(length)) and length.value > 1:
                text = ctypes.wstring_at(pointer, length.value).rstrip("\x00").strip()
                if text:
                    return text
    except (AttributeError, OSError, ValueError):
        pass
    return ""


# --- Fenêtres / Windows ------------------------------------------------------------------------------------------

def _enum(enumerate_function, *args) -> list[int]:
    handles: list[int] = []

    @WNDENUMPROC
    def collect(hwnd, _):
        if hwnd:
            handles.append(hwnd)
        return True

    enumerate_function(*args, collect, 0)
    return handles


def top_level_windows() -> list[int]:
    return _enum(_user32().EnumWindows)


def window_title(hwnd: int) -> str:
    """Titre d'une fenêtre. InternalGetWindowText n'envoie aucun message : une application figée ne bloque pas la liste.

    Window title. InternalGetWindowText sends no message: a frozen application cannot stall the list.
    """
    buffer = ctypes.create_unicode_buffer(512)
    copied = _user32().InternalGetWindowText(hwnd, buffer, len(buffer))
    return buffer.value[:max(0, copied)]


def is_window_visible(hwnd: int) -> bool:
    return bool(_user32().IsWindowVisible(hwnd))


def window_class(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    copied = _user32().GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value[:max(0, copied)]


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    _user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_cloaked(hwnd: int) -> bool:
    """Fenêtre « visible » mais pas affichée (application UWP suspendue, autre bureau virtuel…).

    "Visible" window that is not shown (suspended UWP app, other virtual desktop…).
    """
    try:
        dwmapi = system_dll("dwmapi")
    except (AttributeError, OSError):
        return False
    value = wintypes.DWORD()
    result = dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), wintypes.DWORD(DWMWA_CLOAKED),
                                          ctypes.byref(value), ctypes.sizeof(value))
    return result == 0 and value.value != 0


def is_task_window(hwnd: int) -> bool:
    """Approximation des fenêtres montrées par Alt+Tab et la barre des tâches.

    Approximation of the windows shown by Alt+Tab and the taskbar.
    """
    u = _user32()
    if not u.IsWindowVisible(hwnd):
        return False
    ex_style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    app_window = bool(ex_style & WS_EX_APPWINDOW)
    if ex_style & WS_EX_TOOLWINDOW and not app_window:
        return False
    owner = u.GetWindow(hwnd, GW_OWNER)
    # Fenêtres possédées (boîtes de dialogue, palettes) ignorées, sauf si leur propriétaire est caché.
    # Owned windows (dialogs, palettes) are skipped unless their owner is hidden.
    if owner and not app_window and u.IsWindowVisible(owner):
        return False
    return not is_cloaked(hwnd)


def uwp_app_pid(frame_hwnd: int, frame_pid: int) -> int:
    """Vrai processus d'une application UWP hébergée par ApplicationFrameHost, ou 0.

    Real process of a UWP app hosted by ApplicationFrameHost, or 0.
    """
    for child in _enum(_user32().EnumChildWindows, frame_hwnd):
        if window_class(child) == UWP_CORE_WINDOW:
            pid = window_pid(child)
            if pid and pid != frame_pid:
                return pid
    return 0


def post_close(hwnd: int) -> bool:
    """Demande à une fenêtre de se fermer, exactement comme son bouton X. / Asks a window to close, exactly like its X button."""
    return bool(_user32().PostMessageW(hwnd, WM_CLOSE, 0, 0))


# --- Raccourci global / Global hotkey ----------------------------------------------------------------------------

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000


def create_mutex(name: str) -> int:
    """Crée (ou ouvre) un mutex nommé et le garde jusqu'à la fin du processus ; 0 en cas d'échec.

    Creates (or opens) a named mutex and keeps it until the process ends; 0 on failure.
    """
    kernel32 = system_dll("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    return kernel32.CreateMutexW(None, False, name) or 0


ASFW_ANY = 0xFFFFFFFF  # n'importe quel processus / any process


def allow_set_foreground() -> bool:
    """Cède le droit de passer au premier plan (seconde instance → première, qui ramène sa fenêtre).

    Hands over the right to come to the front (second instance → first, which brings its window back).
    """
    user32 = system_dll("user32", use_last_error=True)
    user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL
    return bool(user32.AllowSetForegroundWindow(ASFW_ANY))


def register_hotkey(hwnd: int, hotkey_id: int, modifiers: int, virtual_key: int) -> bool:
    """Raccourci clavier valable dans tout Windows ; False si une autre application le possède déjà.

    Keyboard shortcut valid across Windows; False if another application already owns it.
    Windows envoie alors WM_HOTKEY (wParam = ``hotkey_id``) à la fenêtre ``hwnd``.
    Windows then sends WM_HOTKEY (wParam = ``hotkey_id``) to the ``hwnd`` window.
    """
    return bool(_user32().RegisterHotKey(hwnd, hotkey_id, modifiers, virtual_key))


def unregister_hotkey(hwnd: int, hotkey_id: int) -> None:
    _user32().UnregisterHotKey(hwnd, hotkey_id)
