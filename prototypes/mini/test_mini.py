"""Tests du prototype FastSweep Mini (hors écran, sans vrai Windows).

Tests of the FastSweep Mini prototype (offscreen, without a real Windows).
Lancer / Run:  python -m unittest prototypes/mini/test_mini.py
"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QToolButton  # noqa: E402

import fastsweep_mini as mini  # noqa: E402
from fastsweep import processes  # noqa: E402
from fastsweep.models import AppEntry  # noqa: E402

MB = 1024 * 1024


class MiniTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        patcher = patch.object(mini, "is_windows", return_value=False)  # aucune lecture réelle / no real read
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = QSettings(os.path.join(self.tmp(), "s.ini"), QSettings.Format.IniFormat)
        self.panel = mini.MiniPanel(self.settings, tray_available=True)
        self.addCleanup(self.panel.close)
        self.targets = [processes.Target(pid=100 + n, created=n, exe_path=rf"C:\Apps\app{n}.exe", titles=[f"App {n}"],
                                         description=f"App {n}", memory=(n + 1) * MB) for n in range(7)]
        self.panel.popup()
        self.panel.targets_loaded((self.targets, 0))
        self.panel.apps_ready([AppEntry(name="Steam", publisher="Valve", version="2.10"),
                               AppEntry(name="Microsoft Teams", publisher="Microsoft"),
                               AppEntry(name="Notepad++", publisher="Don Ho")])

    def tmp(self):
        import tempfile
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        return folder

    def names(self):
        return [row.findChildren(QLabel)[1].text() for row in self.panel.rows]

    def test_lists_the_five_heaviest_open_apps(self):
        self.assertEqual(self.names(), ["App 6", "App 5", "App 4", "App 3", "App 2"])
        self.assertEqual(self.panel.more_label.text(), "+ 2 autres")
        self.assertEqual(self.panel.close_all_btn.text(), "Tout fermer (7)")
        self.assertTrue(self.panel.summary_label.text().startswith("7 ·"))

    def test_search_shows_installed_apps_and_uninstalls(self):
        QTest.keyClicks(self.panel.search, "te")
        self.assertEqual(self.names(), ["Microsoft Teams", "Notepad++", "Steam"])  # début d’un mot, puis ailleurs / word start, then elsewhere
        self.assertTrue(self.panel.close_all_btn.isHidden())
        self.assertEqual(mini.search_apps(self.panel.apps, "s")[0].name, "Steam")  # début du nom d'abord / name start first
        with patch.object(mini.MessageBox, "question", return_value=mini.MessageBox.StandardButton.Yes), \
                patch.object(self.panel, "run_action", return_value=True) as run:
            QTest.keyClick(self.panel.search, "\r")
        run.assert_called_once()
        self.assertEqual(self.panel.search.text(), "")
        QTest.keyClicks(self.panel.search, "zzz")
        self.assertEqual(self.panel.summary_label.text(), "Aucune application ne correspond")

    def test_close_one_is_instant_and_close_all_asks_first(self):
        with patch.object(self.panel, "run_action", return_value=True) as run:
            self.panel.rows[0].findChild(QToolButton, "miniRowButton").click()
            run.assert_called_once()
            self.assertNotIn("App 6", self.names())  # retour immédiat / instant feedback
            with patch.object(mini.MessageBox, "question", return_value=mini.MessageBox.StandardButton.No):
                self.panel.close_all_btn.click()
            run.assert_called_once()  # refusé : rien de lancé / declined: nothing started

    def test_closed_results_are_recorded_and_reported(self):
        results = [processes.Result(self.targets[0], processes.FORCED),
                   processes.Result(self.targets[1], processes.FAILED, "access_denied")]
        with patch.object(mini.history, "record_operation") as record:
            self.panel.closed(results)
        self.assertEqual(record.call_args.args[1:3], ("close_apps", "partial"))
        self.assertIn("App 1", self.panel.status_label.text())

    def test_tiles_and_language(self):
        with patch.object(mini.MessageBox, "question", return_value=mini.MessageBox.StandardButton.Yes), \
                patch.object(self.panel, "run_action", return_value=True) as run:
            self.panel.tiles["explorer"].click()
            self.panel.tiles["restore"].click()
        self.assertEqual(run.call_count, 2)
        self.panel.toggle_language()
        self.assertEqual(self.panel.close_all_btn.text(), "Close all (7)")
        self.panel.toggle_theme()
        self.assertEqual(self.panel.dark_action.isChecked(), self.panel.dark)


if __name__ == "__main__":
    unittest.main()
