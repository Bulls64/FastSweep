"""Tests de la logique « Applications ouvertes » (reprise de CloseAllPython) avec un faux Windows.

Tests of the "Open applications" logic (taken from CloseAllPython) with a fake Windows.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fastsweep import processes  # noqa: E402
from fake_windows import FAKE_PID, FakeSystem  # noqa: E402

ME = FAKE_PID  # FastSweep dans le faux Windows / FastSweep in the fake Windows


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def make_system():
    system = FakeSystem()
    system.add_process(ME, r"C:\Tools\FastSweep.exe", ppid=50)
    system.add_process(50, r"C:\Windows\System32\cmd.exe", ppid=10)
    system.add_process(10, r"C:\Windows\explorer.exe")
    system.add_process(100, r"C:\Windows\notepad.exe", created=111, memory=4_000_000)
    system.add_process(200, r"C:\Apps\editor.exe", created=222, exits_on_close=False)
    system.add_process(300, r"C:\Windows\System32\ApplicationFrameHost.exe", created=333)
    system.add_process(400, r"C:\Program Files\WindowsApps\Calc\Calculator.exe", created=444)
    system.add_process(500, r"C:\Windows\SystemApps\TextInputHost.exe", created=555)
    system.add_window(1, 10, "Program Manager")
    system.add_window(2, 100, "notes.txt - Notepad")
    system.add_window(3, 100, "todo.txt - Notepad")
    system.add_window(4, 200, "Editor")
    system.add_window(5, 300, "Calculator")
    system.add_window(6, ME, "FastSweep")
    system.add_window(7, 50, "Command Prompt")
    system.add_window(8, 100, "hidden helper", task=False)
    system.add_window(9, 100, "   ")
    system.add_window(10, 500, "Microsoft Text Input Application")
    system.uwp[5] = 400
    system.descriptions[r"C:\Windows\notepad.exe"] = "Bloc-notes"
    return system


class FakeWindowsTestCase(unittest.TestCase):
    def setUp(self):
        self.system = make_system()
        patcher = patch.object(processes, "api", self.system.module())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = FakeClock()

    def reinstall(self, system):
        self.system = system
        patcher = patch.object(processes, "api", system.module())
        patcher.start()
        self.addCleanup(patcher.stop)


class DiscoveryTests(FakeWindowsTestCase):
    def test_lists_task_windows_only_and_resolves_uwp(self):
        windows = processes.list_windows(frozenset({ME}))
        titles = {w.title for w in windows}
        self.assertNotIn("hidden helper", titles)
        self.assertNotIn("FastSweep", titles)
        self.assertNotIn("", titles)
        calc = next(w for w in windows if w.title == "Calculator")
        self.assertEqual((calc.pid, calc.hwnd_pid, calc.app_name), (400, 300, "Calculator"))
        self.assertFalse(calc.protected)

    def test_explorer_is_listed_but_protected(self):
        explorer = next(w for w in processes.list_windows() if w.title == "Program Manager")
        self.assertTrue(explorer.protected)

    def test_own_process_is_excluded_but_not_an_unrelated_parent(self):
        self.assertEqual(processes.own_pids(), frozenset({ME}))

    def test_pyinstaller_launcher_is_excluded_too(self):
        self.system.processes[ME]["ppid"] = 60
        self.system.add_process(60, r"C:\Tools\FastSweep.exe")
        self.assertEqual(processes.own_pids(), frozenset({ME, 60}))

    def test_group_targets_one_per_process(self):
        targets = processes.group_targets([w for w in processes.list_windows() if "Notepad" in w.title])
        self.assertEqual(len(targets), 1)
        self.assertEqual(sorted(targets[0].titles), ["notes.txt - Notepad", "todo.txt - Notepad"])
        self.assertEqual(sorted(targets[0].hwnds), [2, 3])

    def test_open_applications_leaves_out_windows_and_fastsweep(self):
        apps, protected = processes.open_applications()
        names = [t.display_name for t in apps]
        self.assertEqual(names, ["Calculator", "cmd", "editor", "Bloc-notes"])  # triés par exécutable / sorted by exe
        self.assertEqual(protected, 2)  # Explorateur et TextInputHost / Explorer and TextInputHost
        notepad = next(t for t in apps if t.pid == 100)
        self.assertEqual((notepad.memory, notepad.app_name), (4_000_000, "notepad"))
        self.assertEqual(next(t for t in apps if t.pid == 200).memory, None)

    def test_display_name_falls_back_to_the_pid(self):
        self.assertEqual(processes.Target(7, 1, None).display_name, "PID 7")

    def test_processes_of_an_install_folder(self):
        self.system.add_process(600, r"C:\Program Files\Acme\acme.exe", created=600)
        self.system.add_process(601, r"C:\Program Files\Acme\bin\helper.exe", created=601)
        self.system.add_process(602, r"C:\Program Files\AcmeOther\other.exe", created=602)  # pas dans le dossier / not inside
        self.system.add_process(603, r"C:\Program Files\Acme\locked.exe", created=603, deny=True)  # illisible / unreadable
        found = processes.processes_in_folder([r"C:\Program Files\Acme\\"])
        self.assertEqual([t.pid for t in found], [600, 601])
        self.assertEqual(processes.processes_in_folder(["C:\\", "", r"C:"]), [])  # trop large / too broad
        self.assertEqual([t.pid for t in processes.processes_in_folder([r"c:\program files\acme"])], [600, 601])

    def test_install_folder_never_offers_windows_or_fastsweep(self):
        pids = {t.pid for t in processes.processes_in_folder([r"C:\Windows"])}
        self.assertNotIn(10, pids)  # explorer.exe protégé / protected
        self.assertIn(100, pids)
        self.assertEqual(processes.processes_in_folder([r"C:\Tools"]), [])  # FastSweep lui-même / itself


class ShutdownTests(FakeWindowsTestCase):
    def setUp(self):
        super().setUp()
        self.windows = processes.list_windows(frozenset({ME}))

    def targets(self, text):
        return processes.group_targets([w for w in self.windows if text.casefold() in w.title.casefold()])

    def close(self, targets, force=False, timeout=5):
        return processes.close_processes(targets, timeout, force=force, sleep=self.clock.sleep, clock=self.clock)

    def test_force_is_immediate_with_a_nonzero_exit_code(self):
        [result] = processes.force_processes(self.targets("notepad"))
        self.assertEqual(result.status, processes.FORCED)
        self.assertEqual(self.system.terminated, [(100, 1)])
        self.assertEqual(self.system.posted, [])  # aucun WM_CLOSE : pas d'attente / no WM_CLOSE: no waiting

    def test_graceful_close_posts_wm_close_to_every_window(self):
        [result] = self.close(self.targets("notepad"))
        self.assertEqual(result.status, processes.CLOSED)
        self.assertEqual(sorted(self.system.posted), [2, 3])
        self.assertEqual(self.system.terminated, [])

    def test_survivor_is_reported_not_killed_without_force(self):
        [result] = self.close(self.targets("editor"))
        self.assertEqual(result.status, processes.STILL_RUNNING)
        self.assertEqual(self.system.terminated, [])
        self.assertGreaterEqual(self.clock.now, 5)

    def test_survivor_is_force_stopped_with_force(self):
        [result] = self.close(self.targets("editor"), force=True)
        self.assertEqual(result.status, processes.FORCED)
        self.assertEqual(self.system.terminated, [(200, 1)])

    def test_uwp_app_closes_through_its_frame_without_touching_frame_host(self):
        [result] = self.close(self.targets("calculator"))
        self.assertEqual(result.status, processes.CLOSED)
        self.assertEqual(self.system.posted, [5])
        self.assertTrue(self.system.processes[300]["alive"])

    def test_protected_process_is_never_touched(self):
        for action in (lambda t: self.close(t, force=True), processes.force_processes):
            [result] = action(self.targets("program manager"))
            self.assertEqual(result.status, processes.PROTECTED)
        self.assertEqual((self.system.posted, self.system.terminated), ([], []))

    def test_pid_reuse_is_detected(self):
        targets = self.targets("editor")
        self.system.processes[200]["created"] = 999  # le PID 200 appartient à un autre processus / PID reused
        for action in (lambda t: self.close(t, force=True), processes.force_processes):
            [result] = action(targets)
            self.assertEqual((result.status, result.error_key), (processes.FAILED, "process_changed"))
        self.assertEqual(self.system.terminated, [])

    def test_already_exited_counts_as_closed(self):
        targets = self.targets("editor")
        self.system.processes[200]["alive"] = False
        self.assertEqual(processes.force_processes(targets)[0].status, processes.CLOSED)

    def test_access_denied_is_reported(self):
        targets = self.targets("editor")
        self.system.processes[200]["deny"] = True
        [result] = processes.force_processes(targets)
        self.assertEqual((result.status, result.error_key), (processes.FAILED, "access_denied"))

    def test_unverifiable_process_is_refused(self):
        [result] = processes.force_processes([processes.Target(200, 0, r"C:\Apps\editor.exe", ["Editor"])])
        self.assertEqual((result.status, result.error_key), (processes.FAILED, "access_denied"))
        self.assertEqual(self.system.terminated, [])

    def test_results_are_reported_live(self):
        seen = []
        processes.close_processes(self.targets("notepad") + self.targets("editor"), 2, on_result=seen.append,
                                  sleep=self.clock.sleep, clock=self.clock)
        self.assertEqual([r.status for r in seen], [processes.CLOSED, processes.STILL_RUNNING])
        self.assertEqual(seen[0].elapsed, 0)
        self.assertGreaterEqual(seen[1].elapsed, 2)

    def test_force_terminates_everything_before_waiting(self):
        targets = self.targets("notepad") + self.targets("editor")
        self.system.calls.clear()
        results = processes.force_processes(targets)
        self.assertEqual([r.status for r in results], [processes.FORCED, processes.FORCED])
        calls = self.system.calls
        first_wait = calls.index(("wait", targets[0].pid), calls.index(("terminate", targets[0].pid)) + 1)
        self.assertLess(calls.index(("terminate", targets[1].pid)), first_wait, calls)

    def test_summarize(self):
        counts = processes.summarize(self.close(self.targets("notepad") + self.targets("editor")))
        self.assertEqual((counts[processes.CLOSED], counts[processes.STILL_RUNNING]), (1, 1))


class ExplorerWindowTests(FakeWindowsTestCase):
    def setUp(self):
        super().setUp()
        self.system.processes[10]["exits_on_close"] = False  # fermer une fenêtre de dossier ne quitte pas explorer.exe
        self.system.add_window(21, 10, "Documents", cls="CabinetWClass")
        self.system.add_window(22, 10, "Downloads", cls="CabinetWClass")
        self.system.add_window(23, 10, "Taskbar", cls="Shell_TrayWnd")
        self.system.add_window(24, 10, "Hidden", cls="CabinetWClass", visible=False)
        self.system.add_window(25, 100, "Impostor", cls="CabinetWClass")  # pas explorer.exe / not explorer.exe

    def test_only_file_explorer_folder_windows_are_closed(self):
        self.assertEqual(processes.close_explorer_windows(), 2)
        self.assertEqual(sorted(self.system.posted), [21, 22])
        self.assertEqual(self.system.terminated, [])
        self.assertTrue(self.system.processes[10]["alive"])

    def test_nothing_to_close(self):
        self.system.windows = [w for w in self.system.windows if w["cls"] != "CabinetWClass"]
        self.assertEqual(processes.close_explorer_windows(), 0)


def explorer_system():
    system = FakeSystem()
    system.add_process(10, r"C:\Windows\explorer.exe", created=100)  # le shell / the shell
    system.add_process(11, r"C:\Windows\explorer.exe", created=110)  # fenêtres de dossiers séparées / separate folder windows
    system.add_process(12, r"C:\Windows\explorer.exe", created=120, session=2)  # shell d'un autre utilisateur / another user's
    system.add_process(20, r"C:\Windows\notepad.exe", created=200)
    return system


class RestartExplorerTests(FakeWindowsTestCase):
    def setUp(self):
        super().setUp()
        self.reinstall(explorer_system())

    def alive(self, pid):
        return self.system.processes[pid]["alive"]

    def test_windows_restarts_the_shell(self):
        def sleep(seconds):
            self.clock.sleep(seconds)
            if self.clock.now >= 1 and 30 not in self.system.processes:
                self.system.add_process(30, r"C:\Windows\explorer.exe", created=300)  # winlogon

        self.assertEqual(processes.restart_explorer(sleep=sleep, clock=self.clock), "restarted")
        self.assertEqual(sorted(pid for pid, _ in self.system.terminated), [10, 11])
        self.assertTrue(all(code == 1 for _, code in self.system.terminated))  # sortie « inattendue » / "unexpected" exit
        self.assertTrue(self.alive(12) and self.alive(20))
        self.assertNotIn(("start_explorer", None), self.system.calls)

    def test_started_when_windows_does_not(self):
        self.assertEqual(processes.restart_explorer(sleep=self.clock.sleep, clock=self.clock), "started")
        self.assertIn(("start_explorer", None), self.system.calls)
        self.assertGreaterEqual(self.clock.now, processes.EXPLORER_RESTART_WAIT)

    def test_no_shell_running_starts_it(self):
        for pid in (10, 11):
            self.system.processes[pid]["alive"] = False
        self.assertEqual(processes.restart_explorer(wait=0, sleep=self.clock.sleep, clock=self.clock), "started")

    def test_access_denied(self):
        for pid in (10, 11):
            self.system.processes[pid]["deny"] = True
        # Refus de lecture : ces processus ne sont même pas vus ; rien n'est arrêté, Windows… / Unreadable: not even seen.
        self.assertEqual(processes.restart_explorer(wait=0, sleep=self.clock.sleep, clock=self.clock), "started")
        self.assertEqual(self.system.terminated, [])

    def test_one_stopped_is_enough(self):
        self.system.processes[11]["deny"] = True
        self.assertEqual(processes.restart_explorer(wait=0, sleep=self.clock.sleep, clock=self.clock), "started")
        self.assertEqual([pid for pid, _ in self.system.terminated], [10])

    def test_terminate_refused_is_reported(self):
        module = self.system.module()

        def refuse(handle, exit_code=1):
            error = OSError(5, "denied")
            error.winerror = 5
            raise error

        module.terminate = refuse
        with patch.object(processes, "api", module):
            with self.assertRaises(processes.ProcessError) as caught:
                processes.restart_explorer(sleep=self.clock.sleep, clock=self.clock)
        self.assertEqual(caught.exception.key, "access_denied")
        self.assertNotIn(("start_explorer", None), self.system.calls)

    def test_never_started_when_elevated(self):
        self.system.admin = True
        with self.assertRaises(processes.ProcessError) as caught:
            processes.restart_explorer(sleep=self.clock.sleep, clock=self.clock)
        self.assertEqual(caught.exception.key, "explorer_not_restarted")
        self.assertNotIn(("start_explorer", None), self.system.calls)
        self.assertGreaterEqual(self.clock.now, processes.EXPLORER_RESTART_WAIT_ELEVATED)

    def test_elevated_windows_restart_is_still_fine(self):
        self.system.admin = True

        def sleep(seconds):
            self.clock.sleep(seconds)
            if self.clock.now >= 12 and 30 not in self.system.processes:
                self.system.add_process(30, r"C:\Windows\explorer.exe", created=300)

        self.assertEqual(processes.restart_explorer(sleep=sleep, clock=self.clock), "restarted")


MB = 1024 * 1024


class BackgroundTests(unittest.TestCase):
    """Page « Arrière-plan » : mêmes cas que les tests de CloseAllPython. / "Background" page: same cases as CloseAllPython's tests."""

    def setUp(self):
        system = self.system = FakeSystem()
        system.add_process(0, None, name="", memory=0)
        system.add_process(4, None, name="System", memory=2 * MB)
        system.add_process(90, None, name="Memory Compression", memory=900 * MB)
        system.add_process(10, r"C:\Windows\explorer.exe", memory=150 * MB)
        system.add_process(20, r"C:\Windows\System32\svchost.exe", memory=60 * MB)
        system.add_process(100, r"C:\Program Files\Google\Chrome\chrome.exe", created=1, memory=400 * MB)
        system.add_process(101, r"C:\Program Files\Google\Chrome\chrome.exe", created=2, ppid=100, memory=700 * MB)
        system.add_process(200, r"C:\Users\me\OneDrive\OneDrive.exe", created=3, memory=120 * MB)
        system.add_process(300, r"C:\Program Files\Steam\steam.exe", created=4, memory=250 * MB)
        system.add_process(400, r"C:\Windows\System32\ApplicationFrameHost.exe", memory=30 * MB)
        system.add_process(401, r"C:\Program Files\WindowsApps\Calc\Calculator.exe", memory=40 * MB)
        system.add_process(500, r"C:\Program Files\Defender\MsMpEng.exe", memory=300 * MB, deny=True)
        system.add_process(600, r"C:\Tools\tiny.exe", created=6, memory=1 * MB)
        system.add_window(1, 100, "Inbox - Chrome")
        system.add_window(2, 400, "Calculator")
        system.uwp[2] = 401
        system.descriptions[r"C:\Users\me\OneDrive\OneDrive.exe"] = "Microsoft OneDrive"
        patcher = patch.object(processes, "api", system.module())
        patcher.start()
        self.addCleanup(patcher.stop)

    def report(self, **options):
        return processes.background_processes(processes.list_windows(), **options)

    def names(self, report):
        return [p.name for p in report.top]

    def test_top_is_sorted_and_skips_windowed_apps_and_windows(self):
        report = self.report()
        # chrome.exe (la fenêtre et son annexe), l'hôte UWP et son application, et Windows sont écartés.
        # chrome.exe (the window and its helper), the UWP host and its app, and Windows are left out.
        self.assertEqual(self.names(report), ["MsMpEng.exe", "steam.exe", "OneDrive.exe", "tiny.exe"])
        self.assertEqual(report.top[0].memory, 300 * MB)
        self.assertEqual(report.count, 4)
        self.assertEqual(report.total, (300 + 250 + 120 + 1) * MB)

    def test_paths_names_and_access_denied(self):
        by_name = {p.name: p for p in self.report().top}
        self.assertEqual(by_name["steam.exe"].exe_path, r"C:\Program Files\Steam\steam.exe")
        self.assertEqual(by_name["steam.exe"].display_name, "steam")
        self.assertEqual(by_name["OneDrive.exe"].display_name, "Microsoft OneDrive")
        self.assertIsNone(by_name["MsMpEng.exe"].exe_path)  # listé quand même avec son nom / still listed with its name
        self.assertEqual(by_name["MsMpEng.exe"].display_name, "MsMpEng")

    def test_windows_processes_on_request(self):
        report = self.report(include_system=True)
        self.assertEqual(self.names(report)[:3], ["Memory Compression", "MsMpEng.exe", "steam.exe"])
        self.assertIn("explorer.exe", self.names(report))
        self.assertEqual({p.name for p in report.top if p.protected},
                         {"Memory Compression", "explorer.exe", "svchost.exe", "System"})
        self.assertNotIn("", self.names(report))  # le processus inactif / the idle process
        self.assertIsNone(report.top[0].exe_path)

    def test_limit(self):
        self.assertEqual(len(self.report(include_system=True, limit=3).top), 3)
        for pid in range(1000, 1000 + processes.BACKGROUND_LIMIT + 5):
            self.system.add_process(pid, rf"C:\Bg\app{pid}.exe", memory=pid)
        self.assertEqual(processes.BACKGROUND_LIMIT, 20)
        self.assertEqual(len(self.report().top), processes.BACKGROUND_LIMIT)

    def test_same_executable_without_a_parent_window_is_listed(self):
        # Un service Python ne doit pas disparaître parce qu'un programme Python a une fenêtre.
        # A Python service must not vanish because a Python program has a window.
        self.system.add_process(700, r"C:\Python\python.exe", created=7, memory=30 * MB)
        self.system.add_process(701, r"C:\Python\python.exe", created=8, ppid=20, memory=900 * MB)
        self.system.add_window(7, 700, "IDLE Shell")
        report = self.report()
        self.assertEqual((report.top[0].pid, report.top[0].memory), (701, 900 * MB))
        self.assertNotIn(700, [p.pid for p in report.top])

    def test_helpers_of_helpers_stay_with_the_application_but_not_a_reused_pid(self):
        self.system.add_process(102, r"C:\Program Files\Google\Chrome\chrome.exe", created=9, ppid=101, memory=50 * MB)
        # Parent créé après l'enfant : le PID 100 a été repris, ce n'est pas son parent.
        # Parent created after the child: PID 100 was reused, it is not its parent.
        self.system.add_process(800, r"C:\Tools\orphan.exe", created=0.5, ppid=100, memory=80 * MB)
        names = self.names(self.report())
        self.assertNotIn("chrome.exe", names)
        self.assertIn("orphan.exe", names)

    def test_fastsweep_itself_is_never_listed(self):
        self.system.add_process(ME, r"C:\Tools\FastSweep.exe", created=5, memory=999 * MB)
        report = processes.read_background()
        self.assertNotIn(ME, [p.pid for p in report.top])
        self.assertEqual(self.names(report)[0], "MsMpEng.exe")


class RestartTests(unittest.TestCase):
    """Redémarrer un processus en arrière-plan : relu avant l'arrêt, relancé avec sa commande d'origine.

    Restarting a background process: read before stopping, started again with its original command.
    """

    def setUp(self):
        system = self.system = FakeSystem()
        system.add_process(300, r"C:\Program Files\Steam\steam.exe", created=30)
        system.add_process(301, r"C:\Program Files\Steam\steamwebhelper.exe", created=31)
        system.add_process(302, r"C:\Program Files\Steam\steamwebhelper.exe", created=32)
        system.add_process(500, None, created=50, name="MsMpEng.exe")
        system.add_process(20, r"C:\Windows\System32\svchost.exe", created=20)
        system.command_lines[300] = '"C:\\Program Files\\Steam\\steam.exe" -silent'
        system.command_lines[301] = system.command_lines[302] = '"C:\\Program Files\\Steam\\steamwebhelper.exe" -lang=fr'
        patcher = patch.object(processes, "api", system.module())
        patcher.start()
        self.addCleanup(patcher.stop)

    def target(self, pid):
        info = self.system.processes[pid]
        return processes.Target(pid, info["created"], info["path"])

    def test_command_arguments(self):
        self.assertEqual(processes.command_arguments('"C:\\A B\\x.exe" -a "b c"'), '-a "b c"')
        self.assertEqual(processes.command_arguments(r"C:\x.exe /quiet"), "/quiet")
        self.assertEqual(processes.command_arguments('"C:\\A B\\x.exe"'), "")
        self.assertEqual(processes.command_arguments(r"C:\x.exe"), "")

    def test_restart_keeps_the_arguments_and_starts_identical_helpers_once(self):
        results = processes.restart_processes([self.target(300), self.target(301), self.target(302)])
        self.assertEqual([r.status for r in results], [processes.RESTARTED] * 3)
        self.assertEqual(sorted(pid for pid, _ in self.system.terminated), [300, 301, 302])
        self.assertEqual(self.system.started, [
            ("command", '"C:\\Program Files\\Steam\\steam.exe" -silent', r"C:\Program Files\Steam",
             r"C:\Program Files\Steam\steam.exe"),
            ("command", '"C:\\Program Files\\Steam\\steamwebhelper.exe" -lang=fr', r"C:\Program Files\Steam",
             r"C:\Program Files\Steam\steamwebhelper.exe")])
        # Arrêté avant d'être relancé / stopped before being started again
        self.assertLess(self.system.calls.index(("terminate", 300)),
                        self.system.calls.index(("start", self.system.command_lines[300])))

    def test_without_a_readable_command_line_the_executable_alone_is_started(self):
        del self.system.command_lines[300]
        processes.restart_processes([self.target(300)])
        self.assertEqual(self.system.started[0][1], '"C:\\Program Files\\Steam\\steam.exe"')

    def test_unknown_location_or_windows_process_is_never_stopped(self):
        results = processes.restart_processes([self.target(500), self.target(20)])
        self.assertEqual([(r.status, r.error_key) for r in results],
                         [(processes.FAILED, "restart_no_path"), (processes.PROTECTED, None)])
        self.assertEqual(self.system.terminated, [])
        self.assertEqual(self.system.started, [])

    def test_as_administrator_a_normal_process_is_never_restarted_elevated(self):
        self.system.admin = True
        self.system.elevated.update({300: False, 301: True})
        self.system.add_process(400, r"C:\Tools\agent.exe", created=40)
        self.system.elevated[400] = False
        results = processes.restart_processes([self.target(300), self.target(301), self.target(400)])
        by_pid = {r.target.pid: r for r in results}
        self.assertEqual(by_pid[300].error_key, "restart_needs_normal_rights")  # des arguments / has arguments
        self.assertEqual(by_pid[301].status, processes.RESTARTED)  # était déjà administrateur / was already elevated
        self.assertEqual(by_pid[400].status, processes.RESTARTED)
        self.assertNotIn(300, [pid for pid, _ in self.system.terminated])
        self.assertIn(("unelevated", r"C:\Tools\agent.exe"), self.system.started)  # par l'Explorateur / through Explorer
        self.assertIn(("command", self.system.command_lines[301], r"C:\Program Files\Steam",
                       self.system.processes[301]["path"]), self.system.started)

    def test_as_administrator_unknown_rights_are_treated_as_normal_rights(self):
        # Droits illisibles : jamais relancé en administrateur. / Unreadable rights: never restarted as administrator.
        self.system.admin = True
        self.system.add_process(400, r"C:\Tools\agent.exe", created=40)
        results = processes.restart_processes([self.target(300), self.target(400)])
        by_pid = {r.target.pid: r for r in results}
        self.assertEqual(by_pid[300].error_key, "restart_needs_normal_rights")
        self.assertEqual(self.system.started, [("unelevated", r"C:\Tools\agent.exe")])

    def test_the_program_started_is_the_one_windows_reports(self):
        # Ligne de commande réécrite ou chemin sans guillemets : seul le fichier de Windows est lancé.
        # Rewritten command line or unquoted path: only the file Windows reports is started.
        self.system.command_lines[300] = r"C:\Program Files\Steam\steam.exe -silent"
        processes.restart_processes([self.target(300)])
        self.assertEqual(self.system.started[0][3], r"C:\Program Files\Steam\steam.exe")

    def test_start_failure_and_vanished_process(self):
        self.system.start_error = OSError("blocked by policy")
        result = processes.restart_processes([self.target(300)])[0]
        self.assertEqual((result.status, result.error_key, result.detail), (processes.FAILED, "restart_failed", "blocked by policy"))
        self.system.start_error = None
        self.system.processes[301]["alive"] = False  # déjà terminé : relancé quand même / already gone: started anyway
        self.assertEqual(processes.restart_processes([self.target(301)])[0].status, processes.RESTARTED)
        stale = processes.Target(302, 999, self.system.processes[302]["path"])  # PID repris / reused PID
        self.assertEqual(processes.restart_processes([stale])[0].error_key, "process_changed")


@unittest.skipUnless(sys.platform == "win32", "Win32 réel : Windows uniquement / real Win32: Windows only")
class RealWindowsTests(unittest.TestCase):
    """Appels ctypes réels (x64 et ARM64 dans la CI) : rien n'est fermé, seulement lu.

    Real ctypes calls (x64 and ARM64 in CI): nothing is closed, only read.
    """

    def test_process_reading(self):
        from fastsweep import winproc
        me = os.getpid()
        self.assertIn(me, winproc.process_table())
        path, created = winproc.process_info(me)
        self.assertEqual(os.path.normcase(path), os.path.normcase(sys.executable))
        self.assertGreater(created, 0)
        self.assertIsInstance(winproc.session_of(me), int)
        self.assertEqual(winproc.current_session(), winproc.session_of(me))
        self.assertIsInstance(winproc.file_description(sys.executable), str)
        self.assertGreater(winproc.private_memory(me) or 0, 0)
        self.assertEqual(winproc.process_info(0x7FFFFFF0), (None, 0))  # PID inexistant / no such PID
        handle = winproc.open_process(me, winproc.PROCESS_QUERY_LIMITED_INFORMATION | winproc.SYNCHRONIZE)
        try:
            self.assertEqual(winproc.creation_time(handle), created)
            self.assertFalse(winproc.wait(handle, 0))  # toujours en vie / still alive
        finally:
            winproc.close_handle(handle)
        with self.assertRaises(OSError):
            winproc.open_process(0x7FFFFFF0, winproc.PROCESS_QUERY_LIMITED_INFORMATION)

    def test_window_reading(self):
        from fastsweep import winproc
        for hwnd in winproc.top_level_windows()[:200]:
            winproc.is_task_window(hwnd)
            self.assertIsInstance(winproc.window_title(hwnd), str)
            self.assertIsInstance(winproc.window_class(hwnd), str)
            self.assertIsInstance(winproc.window_pid(hwnd), int)
        apps, protected = processes.open_applications()  # le vrai bureau du runner / the runner's real desktop
        self.assertNotIn(os.getpid(), {target.pid for target in apps})
        self.assertGreaterEqual(protected, 0)
        self.assertTrue(winproc.explorer_path().casefold().endswith("\\explorer.exe"))

    def test_system_processes_and_background_report(self):
        from fastsweep import winproc
        table = {p.pid: p for p in winproc.system_processes()}
        me = table[os.getpid()]
        self.assertEqual(me.name.casefold(), os.path.basename(sys.executable).casefold())
        self.assertGreater(me.private_memory, 0)
        self.assertGreater(me.created, 0)
        self.assertIn(4, table)  # System
        report = processes.read_background(include_system=True)
        self.assertLessEqual(len(report.top), processes.BACKGROUND_LIMIT)
        self.assertGreaterEqual(report.count, len(report.top))
        self.assertNotIn(os.getpid(), [p.pid for p in report.top])

    def test_command_line_and_elevation_of_this_process(self):
        from fastsweep import winproc
        line = winproc.command_line(os.getpid())
        self.assertIn(os.path.basename(sys.executable).casefold(), (line or "").casefold())
        self.assertIn(winproc.is_elevated(os.getpid()), (True, False))
        self.assertIsNone(winproc.command_line(0x7FFFFFF0))
        self.assertTrue(os.path.isfile(os.path.join(winproc.system_directory(), "Taskmgr.exe")))

    def test_global_hotkey_registration(self):
        from fastsweep import winproc
        # Ctrl+Alt+Maj+F24 : une combinaison que rien n'utilise ; hwnd 0 = raccourci du thread.
        # Ctrl+Alt+Shift+F24: a combination nothing uses; hwnd 0 = thread hotkey.
        modifiers = winproc.MOD_CONTROL | winproc.MOD_ALT | winproc.MOD_SHIFT | winproc.MOD_NOREPEAT
        self.assertTrue(winproc.register_hotkey(0, 0x4654, modifiers, 0x87))
        try:
            self.assertFalse(winproc.register_hotkey(0, 0x4655, modifiers, 0x87))  # déjà pris / already taken
        finally:
            winproc.unregister_hotkey(0, 0x4654)


if __name__ == "__main__":
    unittest.main()
