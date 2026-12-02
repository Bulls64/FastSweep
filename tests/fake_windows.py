"""Faux Windows en mémoire à la place de ``fastsweep.winproc``, pour tester la logique sur tout système.

In-memory fake Windows replacing ``fastsweep.winproc``, to test the logic on any system.
"""
import ntpath
import types

from fastsweep.winproc import SystemProcess


class FakeWinError(OSError):
    def __init__(self, code):
        super().__init__(code, f"winerror {code}")
        self.winerror = code


# PID de FastSweep dans le faux Windows : jamais celui d'un faux processus, quel que soit le vrai PID des tests.
# FastSweep's PID in the fake Windows: never a fake process's, whatever the tests' real PID.
FAKE_PID = 4_242_424


class FakeSystem:
    def __init__(self):
        self.processes = {}
        self.windows = []
        self.uwp = {}
        self.posted = []
        self.terminated = []
        self.calls = []  # ("terminate" | "wait" | "start_explorer", pid), dans l'ordre / in call order
        self.admin = False
        self.descriptions = {}
        self.command_lines = {}  # pid -> ligne de commande / command line
        self.elevated = {}  # pid -> True / False (absent : inconnu / unknown)
        self.started = []  # ("command", ligne, dossier) ou ("unelevated", exe) / or
        self.start_error = None

    def add_process(self, pid, path, created=1000, ppid=0, exits_on_close=True, deny=False, memory=0, session=1, name=None):
        self.processes[pid] = {"path": path, "created": created, "ppid": ppid, "alive": True,
                               "exits_on_close": exits_on_close, "deny": deny, "memory": memory, "session": session,
                               "name": ntpath.basename(path or "") if name is None else name}

    def add_window(self, hwnd, pid, title, task=True, cls="", visible=True):
        self.windows.append({"hwnd": hwnd, "pid": pid, "title": title, "task": task, "cls": cls, "visible": visible})

    def _window(self, hwnd):
        return next((w for w in self.windows if w["hwnd"] == hwnd), None)

    def start_explorer(self):
        self.calls.append(("start_explorer", None))
        pid = 9000 + len(self.calls)
        self.add_process(pid, r"C:\Windows\explorer.exe", created=pid)

    def module(self):
        system = self
        mod = types.SimpleNamespace()
        mod.PROCESS_TERMINATE = 0x1
        mod.PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        mod.SYNCHRONIZE = 0x100000
        mod.ERROR_ACCESS_DENIED = 5
        mod.ERROR_INVALID_PARAMETER = 87
        mod.UWP_FRAME_HOST = "applicationframehost.exe"

        def open_process(pid, access):
            proc = system.processes.get(pid)
            if proc is None or not proc["alive"]:
                raise FakeWinError(87)
            if proc["deny"]:
                raise FakeWinError(5)
            return ("handle", pid)

        def process_info(pid):
            proc = system.processes.get(pid)
            if proc is None or proc["deny"] or not proc["alive"]:
                return None, 0
            return proc["path"], proc["created"]

        def terminate(handle, exit_code=1):
            system.processes[handle[1]]["alive"] = False
            system.terminated.append((handle[1], exit_code))
            system.calls.append(("terminate", handle[1]))

        def wait(handle, ms):
            system.calls.append(("wait", handle[1]))
            return not system.processes[handle[1]]["alive"]

        def top_level_windows():
            # Les fenêtres d'un processus terminé disparaissent aussi. / A finished process's windows are gone too.
            return [w["hwnd"] for w in system.windows if system.processes.get(w["pid"], {"alive": True})["alive"]]

        def post_close(hwnd):
            system.posted.append(hwnd)
            window = system._window(hwnd)
            if window:
                proc = system.processes.get(system.uwp.get(hwnd, window["pid"]))
                if proc and proc["exits_on_close"]:
                    proc["alive"] = False
            return True

        def session_of(pid):
            proc = system.processes.get(pid)
            return proc["session"] if proc and proc["alive"] else None

        mod.open_process = open_process
        mod.close_handle = lambda handle: None
        mod.creation_time = lambda handle: system.processes[handle[1]]["created"]
        mod.wait = wait
        mod.terminate = terminate
        mod.process_info = process_info
        mod.process_table = lambda: {pid: (p["ppid"], ntpath.basename(p["path"] or ""))
                                     for pid, p in system.processes.items() if p["alive"]}
        mod.session_of = session_of
        mod.current_session = lambda: 1
        mod.private_memory = lambda pid: system.processes.get(pid, {}).get("memory") or None
        mod.system_processes = lambda: [
            SystemProcess(pid, p["ppid"], p["name"], p["created"], p["memory"], p["session"])
            for pid, p in system.processes.items() if p["alive"]]
        mod.file_description = lambda path: system.descriptions.get(path, "")
        mod.is_admin = lambda: system.admin
        mod.current_pid = lambda: FAKE_PID

        def start(kind, *args):
            if system.start_error:
                raise system.start_error
            system.started.append((kind, *args))
            system.calls.append(("start", args[0]))

        mod.command_line = lambda pid: system.command_lines.get(pid)
        mod.is_elevated = lambda pid: system.elevated.get(pid)
        mod.start_command = lambda command, cwd, exe: start("command", command, cwd, exe)
        mod.start_unelevated = lambda exe: start("unelevated", exe)
        mod.start_explorer = system.start_explorer
        mod.top_level_windows = top_level_windows
        mod.is_task_window = lambda hwnd: system._window(hwnd)["task"]
        mod.window_title = lambda hwnd: system._window(hwnd)["title"]
        mod.window_pid = lambda hwnd: system._window(hwnd)["pid"] if system._window(hwnd) else 0
        mod.uwp_app_pid = lambda hwnd, frame_pid: system.uwp.get(hwnd, 0)
        mod.post_close = post_close
        mod.window_class = lambda hwnd: system._window(hwnd)["cls"]
        mod.is_window_visible = lambda hwnd: system._window(hwnd)["visible"]
        return mod
