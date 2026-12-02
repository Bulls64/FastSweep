"""Applications ouvertes : fenêtres d'Alt+Tab, fermeture des applications et de l'Explorateur (repris de CloseAllPython).

Open applications: Alt+Tab windows, closing applications and File Explorer (taken from CloseAllPython).

Tout accès au système passe par ``api`` (le module ``winproc``), que les tests remplacent par un faux Windows.
Every system access goes through ``api`` (the ``winproc`` module), which the tests replace with a fake Windows.
"""
from __future__ import annotations

import ntpath
import os
import time
from dataclasses import dataclass, field

from . import winproc as api

# Processus qui gardent Windows utilisable : leurs fenêtres ne sont jamais fermées.
# Processes that keep Windows usable: their windows are never closed.
PROTECTED_EXECUTABLES = frozenset({
    "applicationframehost.exe", "csrss.exe", "ctfmon.exe", "dwm.exe", "explorer.exe",
    "fontdrvhost.exe", "lockapp.exe", "logonui.exe", "lsass.exe", "runtimebroker.exe",
    "searchapp.exe", "searchhost.exe", "searchui.exe", "services.exe", "shellexperiencehost.exe",
    "shellhost.exe", "sihost.exe", "smss.exe", "startmenuexperiencehost.exe", "svchost.exe",
    "taskhostw.exe", "textinputhost.exe", "wininit.exe", "winlogon.exe",
})
SYSTEM_PIDS = frozenset({0, 4})
EXPLORER_WINDOW_CLASSES = frozenset({"cabinetwclass", "exploremwclass"})

CLOSED, FORCED, STILL_RUNNING, FAILED, PROTECTED = "closed", "forced", "still_running", "failed", "protected"
RESTARTED = "restarted"
FORCE_WAIT_MS = 3000  # attente commune après TerminateProcess / shared wait after TerminateProcess
DEFAULT_GRACEFUL_TIMEOUT = 10  # secondes laissées aux applications en fermeture douce / seconds given in graceful mode


def exe_name(path: str | None) -> str:
    return ntpath.basename(path).casefold() if path else ""


def is_protected(pid: int, exe_path: str | None) -> bool:
    return pid in SYSTEM_PIDS or exe_name(exe_path) in PROTECTED_EXECUTABLES


class _Keyed:
    """Un processus désigné par son PID et son heure de création, jamais par un PID réutilisé.

    A process designated by its PID and creation time, never by a reused PID.
    """

    @property
    def key(self) -> tuple[int, int]:
        return self.pid, self.created

    @property
    def display_name(self) -> str:
        return self.description or self.app_name or f"PID {self.pid}"


class _Process(_Keyed):
    """Ce que partagent fenêtres et cibles : nom d'application tiré du chemin, protection.

    What windows and targets share: application name taken from the path, protection.
    """

    @property
    def app_name(self) -> str:
        return ntpath.splitext(ntpath.basename(self.exe_path))[0] if self.exe_path else ""

    @property
    def protected(self) -> bool:
        return is_protected(self.pid, self.exe_path)


@dataclass(frozen=True)
class WindowInfo(_Process):
    hwnd: int
    hwnd_pid: int  # processus propriétaire de la fenêtre (ApplicationFrameHost pour l'UWP) / owner (ApplicationFrameHost for UWP)
    pid: int  # processus à fermer / process to close
    created: int  # heure de création de ``pid`` : détecte un PID réutilisé / creation time of ``pid``: detects PID reuse
    title: str
    exe_path: str | None


@dataclass(eq=False)
class Target(_Process):
    pid: int
    created: int
    exe_path: str | None
    titles: list[str] = field(default_factory=list)
    hwnds: list[int] = field(default_factory=list)
    description: str = ""  # FileDescription de l'exécutable / of the executable
    memory: int | None = None  # mémoire privée en octets / private memory in bytes


@dataclass
class Result:
    target: Target
    status: str
    error_key: str | None = None
    detail: str = ""
    elapsed: float = 0.0  # secondes entre la demande et le résultat / seconds between the request and the outcome


class ProcessError(Exception):
    def __init__(self, key: str, detail: str = ""):
        super().__init__(key, detail)
        self.key, self.detail = key, detail


def _classify(exc: OSError) -> ProcessError:
    code = getattr(exc, "winerror", None)
    if code == api.ERROR_ACCESS_DENIED:
        return ProcessError("access_denied")
    if code == api.ERROR_INVALID_PARAMETER:
        return ProcessError("process_gone")
    return ProcessError("os_error", str(exc))


# --- Recherche / Discovery ---------------------------------------------------------------------------------------

def own_pids() -> frozenset[int]:
    """PID que FastSweep ne ferme jamais : lui-même et le lanceur PyInstaller qui l'a démarré (même exécutable).

    PIDs FastSweep never closes: itself and the PyInstaller launcher that started it (same executable).
    """
    me = os.getpid()
    pids = {me}
    table = api.process_table()
    parent = table.get(me, (0, ""))[0]
    if parent and table.get(parent, (0, ""))[1].casefold() == table.get(me, (0, ""))[1].casefold():
        pids.add(parent)
    pids.discard(0)
    return frozenset(pids)


def list_windows(exclude_pids: frozenset[int] = frozenset()) -> list[WindowInfo]:
    """Fenêtres qu'un utilisateur voit dans Alt+Tab, avec leur vrai processus. / Windows a user sees in Alt+Tab, with their real process."""
    cache: dict[int, tuple[str | None, int]] = {}

    def info(pid: int) -> tuple[str | None, int]:
        if pid not in cache:
            cache[pid] = api.process_info(pid)
        return cache[pid]

    windows = []
    for hwnd in api.top_level_windows():
        try:
            if not api.is_task_window(hwnd):
                continue
            title = api.window_title(hwnd).strip()
            hwnd_pid = api.window_pid(hwnd)
        except OSError:
            continue  # fenêtre disparue entre-temps / window gone in between
        if not title or not hwnd_pid:
            continue
        pid = hwnd_pid
        path, created = info(pid)
        if exe_name(path) == api.UWP_FRAME_HOST:
            app_pid = api.uwp_app_pid(hwnd, hwnd_pid)
            if app_pid:
                pid = app_pid
                path, created = info(pid)
        if pid in exclude_pids or hwnd_pid in exclude_pids:
            continue
        windows.append(WindowInfo(hwnd, hwnd_pid, pid, created, title, path))
    return windows


def group_targets(windows: list[WindowInfo]) -> list[Target]:
    """Une cible par processus, avec les titres de ses fenêtres. / One target per process, with its window titles."""
    targets: dict[tuple[int, int], Target] = {}
    for w in windows:
        target = targets.setdefault(w.key, Target(w.pid, w.created, w.exe_path))
        target.titles.append(w.title)
        target.hwnds.append(w.hwnd)
    return sorted(targets.values(), key=lambda t: (t.app_name.casefold(), t.pid))


def open_applications() -> tuple[list[Target], int]:
    """(applications à fenêtres que FastSweep peut fermer, nombre de processus Windows protégés écartés).

    (windowed applications FastSweep can close, number of protected Windows processes left out).
    Nom affiché et mémoire lus ici, hors de l'interface. / Display name and memory read here, off the interface.
    """
    targets = group_targets(list_windows(own_pids()))
    closable = [t for t in targets if not t.protected]
    for target in closable:
        target.description = api.file_description(target.exe_path) if target.exe_path else ""
        target.memory = api.private_memory(target.pid)
    return closable, len(targets) - len(closable)


# --- Processus en arrière-plan (repris de CloseAllPython) / Background processes (taken from CloseAllPython) -------

# Entrées du noyau et du gestionnaire de mémoire : partie de Windows, sans fichier exécutable.
# Kernel and memory manager entries: part of Windows, no executable file.
SYSTEM_IMAGE_NAMES = frozenset({"", "system", "secure system", "registry", "memory compression", "memcompression"})
BACKGROUND_LIMIT = 20


@dataclass(frozen=True)
class BackgroundProcess(_Keyed):
    pid: int
    name: str  # nom de l'image (« OneDrive.exe ») / image name ("OneDrive.exe")
    memory: int  # jeu de travail privé en octets / private working set in bytes
    exe_path: str | None  # None si Windows refuse de le dire / None if Windows will not tell
    protected: bool  # partie de Windows / part of Windows
    description: str = ""  # FileDescription de l'exécutable / of the executable
    created: int = 0  # heure de création : détecte un PID réutilisé / creation time: detects a reused PID

    def target(self) -> Target:
        """La cible à terminer ou redémarrer, vérifiée par son heure de création. / The target to end or restart."""
        return Target(self.pid, self.created, self.exe_path, description=self.description or self.app_name)

    @property
    def app_name(self) -> str:
        return ntpath.splitext(self.name)[0] or self.name


@dataclass(frozen=True)
class BackgroundReport:
    top: list  # les BackgroundProcess qui utilisent le plus de mémoire, du plus gros au plus petit / largest first
    count: int  # processus en arrière-plan comptés / background processes counted
    total: int  # leur mémoire, en octets / their memory, in bytes


def background_processes(windows: list[WindowInfo], include_system: bool = False, limit: int = BACKGROUND_LIMIT,
                         exclude_pids: frozenset[int] = frozenset()) -> BackgroundReport:
    """Les processus sans aucune fenêtre, ceux qui utilisent le plus de mémoire d'abord.

    The processes without any window, those using the most memory first.
    Un processus est en arrière-plan s'il n'a pas de fenêtre dans ``windows`` et n'a pas été lancé par une
    application qui en a une : les processus annexes d'un navigateur ou de Steam restent avec lui. Un processus de
    Windows ne compte jamais comme une telle application (l'Explorateur lance presque tout). La mémoire est le jeu de
    travail privé, la colonne « Mémoire » du Gestionnaire des tâches. Les processus de Windows sont écartés sauf avec
    ``include_system`` ; ceux de ``exclude_pids`` (FastSweep lui-même) le sont toujours.
    A process is in the background when it has no window in ``windows`` and was not started by an application that
    has one: a browser's or Steam's helper processes stay with it. A Windows process never counts as such an
    application (Explorer starts nearly everything). Memory is the private working set, the Task Manager's "Memory"
    column. Windows processes are left out unless ``include_system``; those of ``exclude_pids`` (FastSweep itself)
    always are.
    """
    table = api.system_processes()
    by_pid = {p.pid: p for p in table}
    windowed = {w.pid for w in windows} | {w.hwnd_pid for w in windows}
    owners = {pid for pid in windowed if pid in by_pid and not is_protected(pid, by_pid[pid].name)}

    def started_by_an_owner(process) -> bool:
        child = process
        for _ in range(32):
            parent = by_pid.get(child.ppid)
            # Un parent créé après son enfant est un autre processus qui a repris le PID.
            # A parent created after its child is another process that reused the PID.
            if parent is None or parent.pid == child.pid or (parent.created and child.created
                                                              and parent.created > child.created):
                return False
            if parent.pid in owners:
                return True
            child = parent
        return False

    found = []
    for process in table:
        name = process.name.lower()
        if process.pid == 0 or process.pid in windowed or process.pid in exclude_pids or started_by_an_owner(process):
            continue
        protected = process.pid in SYSTEM_PIDS or name in PROTECTED_EXECUTABLES or name in SYSTEM_IMAGE_NAMES
        if protected and not include_system:
            continue
        found.append((process, protected))
    found.sort(key=lambda item: (-item[0].private_memory, item[0].name.casefold(), item[0].pid))
    top = []
    for process, protected in found[:limit]:
        path, created = api.process_info(process.pid) if process.name.lower() not in SYSTEM_IMAGE_NAMES else (None, 0)
        if created and process.created and created != process.created:
            path = None  # PID réutilisé entre-temps : pas le chemin d'un autre programme / PID reused meanwhile
        description = api.file_description(path) if path else ""
        top.append(BackgroundProcess(process.pid, process.name or f"PID {process.pid}", process.private_memory, path,
                                     protected, description, process.created))
    return BackgroundReport(top, len(found), sum(process.private_memory for process, _ in found))


def read_background(include_system: bool = False) -> BackgroundReport:
    """Lecture complète pour la page « Arrière-plan » (hors de l'interface). / Full read for the "Background" page (off the UI)."""
    own = own_pids()
    return background_processes(list_windows(own), include_system, exclude_pids=own)


def _inside(path: str, folder: str) -> bool:
    path, folder = ntpath.normcase(ntpath.normpath(path)), ntpath.normcase(ntpath.normpath(folder)).rstrip("\\")
    return path.startswith(folder + "\\")


def processes_in_folder(folders: list[str]) -> list[Target]:
    """Processus lancés depuis un de ces dossiers (dossier d'installation d'une application), hors Windows et FastSweep.

    Processes started from one of these folders (an application's install folder), except Windows and FastSweep.
    Un dossier trop court (« C:\\ ») ne désigne pas une application : il est ignoré.
    A folder that is too short ("C:\\") does not designate an application: it is ignored.
    """
    roots = [folder for folder in folders if folder and len(ntpath.normpath(folder).rstrip("\\")) > 3]
    if not roots:
        return []
    own = own_pids()
    found = []
    for pid in api.process_table():
        if pid in own or pid in SYSTEM_PIDS:
            continue
        path, created = api.process_info(pid)
        if path and created and not is_protected(pid, path) and any(_inside(path, root) for root in roots):
            found.append(Target(pid, created, path))
    return sorted(found, key=lambda t: (t.app_name.casefold(), t.pid))


# --- Fermeture / Shutdown ----------------------------------------------------------------------------------------

def _open_verified(target: Target, access: int):
    """Ouvre le processus en vérifiant que le PID désigne toujours le même processus.

    Opens the process, making sure the PID still designates the same process.
    """
    if not target.created:
        raise ProcessError("access_denied")  # sans heure de création, pas de vérification : refus / no creation time: refused
    try:
        handle = api.open_process(target.pid, access | api.PROCESS_QUERY_LIMITED_INFORMATION | api.SYNCHRONIZE)
    except OSError as exc:
        raise _classify(exc) from exc
    try:
        if api.creation_time(handle) != target.created:
            raise ProcessError("process_changed")
        if api.wait(handle, 0):
            raise ProcessError("process_gone")
    except OSError as exc:
        api.close_handle(handle)
        raise _classify(exc) from exc
    except ProcessError:
        api.close_handle(handle)
        raise
    return handle


def _error_result(target: Target, error: ProcessError) -> Result:
    if error.key == "process_gone":  # déjà terminé : c'est ce qui était demandé / already gone: what was asked for
        return Result(target, CLOSED)
    return Result(target, FAILED, error.key, error.detail)


def force_processes(targets: list[Target], on_result=None) -> list[Result]:
    """Arrête aussitôt chaque cible (TerminateProcess) ; ``on_result`` reçoit chaque résultat dès qu'il est connu.

    Stops every target at once (TerminateProcess); ``on_result`` gets each result as soon as it is known.
    Tout est arrêté d'abord, puis attendu avec une échéance commune : N applications lentes coûtent FORCE_WAIT_MS
    en tout, pas N fois. / Everything is stopped first, then awaited against one shared deadline.
    """
    results, stopping, start = [], [], time.monotonic()

    def report(result: Result) -> None:
        result.elapsed = time.monotonic() - start
        results.append(result)
        if on_result:
            on_result(result)

    for target in targets:
        if target.protected:
            report(Result(target, PROTECTED))
            continue
        try:
            handle = _open_verified(target, api.PROCESS_TERMINATE)
        except ProcessError as error:
            report(_error_result(target, error))
            continue
        try:
            api.terminate(handle, 1)
        except OSError as exc:
            api.close_handle(handle)
            report(_error_result(target, _classify(exc)))
            continue
        stopping.append((target, handle))
    deadline = start + FORCE_WAIT_MS / 1000
    for target, handle in stopping:
        try:
            api.wait(handle, max(0, int((deadline - time.monotonic()) * 1000)))
        except OSError:
            pass
        finally:
            api.close_handle(handle)
        report(Result(target, FORCED))
    return results


def close_processes(targets: list[Target], timeout: float, force: bool = False, on_result=None, sleep=None,
                    clock=time.monotonic) -> list[Result]:
    """Fermeture douce : WM_CLOSE à toutes les fenêtres, attente jusqu'à ``timeout`` secondes, puis arrêt forcé des
    survivantes si ``force``, sinon elles sont signalées STILL_RUNNING.

    Graceful close: WM_CLOSE to every window, wait up to ``timeout`` seconds, then force-stop the survivors when
    ``force`` is set, otherwise they are reported as STILL_RUNNING.
    Sans ``sleep`` (les tests en passent un faux), l'attente dort sur la poignée d'une survivante : le noyau la
    réveille dès que ce processus se termine. / Without ``sleep``, the wait sleeps on a survivor's handle.
    """
    results, opened = [], []
    start = clock()

    def add(result: Result) -> None:
        result.elapsed = clock() - start
        results.append(result)
        if on_result:
            on_result(result)

    for target in targets:
        if target.protected:
            add(Result(target, PROTECTED))
            continue
        try:
            opened.append((target, _open_verified(target, 0)))
        except ProcessError as error:
            add(_error_result(target, error))
    try:
        if not opened:
            return results
        # Liste de fenêtres fraîche : elles ont pu changer depuis la sélection. / Fresh window list: they may have changed.
        hwnds: dict[tuple[int, int], list[int]] = {}
        for w in list_windows():
            hwnds.setdefault(w.key, []).append(w.hwnd)
        for target, _ in opened:
            for hwnd in hwnds.get(target.key, []):
                api.post_close(hwnd)
        deadline = start + max(0, timeout)
        pending = opened
        while True:
            still = []
            for target, handle in pending:
                try:
                    exited = api.wait(handle, 0)
                except OSError as exc:
                    add(_error_result(target, _classify(exc)))
                    continue
                if exited:
                    add(Result(target, CLOSED))
                else:
                    still.append((target, handle))
            pending = still
            remaining = deadline - clock()
            if not pending or remaining <= 0:
                break
            if sleep is not None:
                sleep(min(0.1, remaining))
            else:
                try:
                    api.wait(pending[0][1], int(min(0.1, remaining) * 1000) + 1)
                except OSError:
                    time.sleep(min(0.1, remaining))
        if force:
            for result in force_processes([target for target, _ in pending]):
                add(result)
        else:
            for target, _ in pending:
                add(Result(target, STILL_RUNNING))
    finally:
        for _, handle in opened:
            api.close_handle(handle)
    return results


# --- Redémarrage / Restart -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Launch:
    """Comment relancer un processus : lu avant de l'arrêter. / How to start a process again: read before stopping it."""

    command: str  # ligne de commande d'origine / original command line
    cwd: str  # dossier de l'exécutable / the executable's folder
    exe_path: str
    unelevated: bool  # FastSweep administrateur, processus normal : passer par l'Explorateur / go through Explorer


def command_arguments(command: str) -> str:
    """Ce qui suit l'exécutable dans une ligne de commande (vide s'il n'y a pas d'argument).

    What follows the executable in a command line (empty if there is no argument).
    """
    command = command.strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        return command[end + 1:].strip() if end > 0 else ""
    return command.partition(" ")[2].strip()


def launch_plan(target: Target) -> Launch:
    """Lit comment relancer ``target`` ; ProcessError si FastSweep ne peut pas le relancer fidèlement.

    Reads how to start ``target`` again; ProcessError if FastSweep cannot start it again faithfully.
    """
    if not target.exe_path:
        raise ProcessError("restart_no_path")
    command = api.command_line(target.pid) or f'"{target.exe_path}"'
    unelevated = False
    if api.is_admin() and api.is_elevated(target.pid) is not True:
        # Ne jamais relancer en administrateur un processus qui tournait avec les droits normaux, ni un processus dont
        # les droits sont illisibles. L'Explorateur le relance sans élévation, mais sans arguments : refusé s'il en avait.
        # Never restart as administrator a process that ran with normal rights, nor one whose rights cannot be read.
        # Explorer restarts it unelevated, but without arguments: refused if it had some.
        if command_arguments(command):
            raise ProcessError("restart_needs_normal_rights")
        unelevated = True
    return Launch(command, ntpath.dirname(target.exe_path), target.exe_path, unelevated)


def restart_processes(targets: list[Target]) -> list[Result]:
    """Arrête puis relance chaque cible avec sa ligne de commande d'origine.

    Stops then starts each target again with its original command line.
    Plusieurs instances avec la même commande (processus annexes) ne sont relancées qu'une fois.
    Several instances with the same command (helper processes) are started only once.
    """
    results, plans = [], {}
    for target in targets:
        if target.protected:
            results.append(Result(target, PROTECTED))
            continue
        try:
            plans[target.key] = launch_plan(target)
        except ProcessError as error:
            results.append(Result(target, FAILED, error.key, error.detail))
    started: set[tuple[str, bool]] = set()
    for result in force_processes([target for target in targets if target.key in plans]):
        if result.status not in (CLOSED, FORCED):
            results.append(result)
            continue
        plan = plans[result.target.key]
        signature = (plan.command.casefold(), plan.unelevated)
        if signature not in started:
            try:
                if plan.unelevated:
                    api.start_unelevated(plan.exe_path)
                else:
                    api.start_command(plan.command, plan.cwd, plan.exe_path)
            except OSError as exc:
                results.append(Result(result.target, FAILED, "restart_failed", str(exc)))
                continue
            started.add(signature)
        results.append(Result(result.target, RESTARTED, elapsed=result.elapsed))
    return results


def summarize(results: list[Result]) -> dict[str, int]:
    counts = {CLOSED: 0, FORCED: 0, STILL_RUNNING: 0, FAILED: 0, PROTECTED: 0, RESTARTED: 0}
    for result in results:
        counts[result.status] += 1
    return counts


# --- Explorateur / File Explorer -------------------------------------------------------------------------------

def explorer_windows() -> list[int]:
    """Fenêtres de dossiers de l'Explorateur (pas le bureau ni la barre des tâches). / File Explorer folder windows."""
    hwnds = []
    for hwnd in api.top_level_windows():
        try:
            if api.window_class(hwnd).casefold() not in EXPLORER_WINDOW_CLASSES or not api.is_window_visible(hwnd):
                continue
            path, _ = api.process_info(api.window_pid(hwnd))
        except OSError:
            continue
        if exe_name(path) == "explorer.exe":
            hwnds.append(hwnd)
    return hwnds


def close_explorer_windows() -> int:
    """Ferme toutes les fenêtres de l'Explorateur (tous leurs onglets) sans toucher à explorer.exe : le bureau, la
    barre des tâches et le menu Démarrer continuent de tourner. Renvoie le nombre de fenêtres fermées.

    Closes every File Explorer window (all its tabs) without touching explorer.exe: the desktop, taskbar and Start
    menu keep running. Returns the number of windows closed.
    """
    return sum(1 for hwnd in explorer_windows() if api.post_close(hwnd))


EXPLORER_RESTART_WAIT = 8.0  # secondes laissées à Windows pour relancer le shell / seconds left to Windows to restart the shell
EXPLORER_RESTART_WAIT_ELEVATED = 20.0  # plus long quand FastSweep ne doit pas le lancer (administrateur) / longer when elevated


def explorer_processes(session: int | None = None) -> list[Target]:
    """Les explorer.exe d'une session Windows (par défaut celle-ci). / The explorer.exe processes of a session (default: this one)."""
    session = api.current_session() if session is None else session
    found = []
    for pid, (_parent, name) in api.process_table().items():
        if name.casefold() != "explorer.exe" or api.session_of(pid) != session:
            continue
        path, created = api.process_info(pid)
        if created:
            found.append(Target(pid, created, path or "explorer.exe"))
    return found


def restart_explorer(wait: float | None = None, sleep=time.sleep, clock=time.monotonic,
                     start_if_missing: bool | None = None) -> str:
    """Arrête l'Explorateur (bureau, barre des tâches, fenêtres de dossiers) et le fait revenir.

    Stops File Explorer (desktop, taskbar, folder windows) and brings it back.
    Chaque explorer.exe de la session est arrêté avec un code de sortie non nul : Windows relance alors le shell de
    lui-même, avec les droits normaux de l'utilisateur. S'il ne l'a pas fait après ``wait`` secondes, FastSweep le
    lance, mais jamais en administrateur : le shell hériterait de ces droits et tout programme lancé depuis la barre
    des tâches tournerait en administrateur sans invite UAC. Renvoie « restarted » (par Windows) ou « started » (par
    FastSweep) ; ProcessError si aucun explorer.exe n'a pu être arrêté, ou « explorer_not_restarted ».
    Every explorer.exe of the session is stopped with a non-zero exit code: Windows then restarts the shell by
    itself, with the user's normal rights. If it has not after ``wait`` seconds, FastSweep starts it, but never as
    administrator: the shell would inherit those rights and every program started from the taskbar would run as
    administrator without a UAC prompt. Returns "restarted" (by Windows) or "started" (by FastSweep); ProcessError
    when no explorer.exe could be stopped, or "explorer_not_restarted".
    """
    if start_if_missing is None:
        start_if_missing = not api.is_admin()
    if wait is None:
        wait = EXPLORER_RESTART_WAIT if start_if_missing else EXPLORER_RESTART_WAIT_ELEVATED
    session = api.current_session()
    old = explorer_processes(session)
    stopped, error = 0, None
    for target in old:
        try:
            handle = _open_verified(target, api.PROCESS_TERMINATE)
        except ProcessError as exc:
            if exc.key == "process_gone":
                stopped += 1
            else:
                error = exc
            continue
        try:
            api.terminate(handle, 1)
            api.wait(handle, FORCE_WAIT_MS)
            stopped += 1
        except OSError as exc:
            error = _classify(exc)
        finally:
            api.close_handle(handle)
    if old and not stopped:
        raise error or ProcessError("os_error", "explorer.exe")
    old_keys = {target.key for target in old}
    deadline = clock() + wait
    while True:
        if any(target.key not in old_keys for target in explorer_processes(session)):
            return "restarted"
        if clock() >= deadline:
            break
        sleep(0.25)
    if not start_if_missing:
        raise ProcessError("explorer_not_restarted")
    api.start_explorer()
    return "started"
