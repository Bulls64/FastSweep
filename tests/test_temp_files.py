"""Tests du nettoyage des fichiers temporaires (vrais dossiers, sans toucher à ceux du PC).

Tests of the temporary files cleanup (real folders, without touching the PC's own).
"""
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastsweep import temp_files  # noqa: E402

# Les tests se placent deux jours plus tard : un fichier créé maintenant (date de création comprise, sous Windows)
# est alors ancien ; un fichier « récent » reçoit une date de modification à ce moment-là.
# Tests stand two days later: a file created now (creation date included, on Windows) is then old; a "recent" file
# gets a modification date at that moment.
NOW = time.time() + 2 * 24 * 3600
OLD = time.time() - 3 * 24 * 3600


def make(path: Path, content: bytes = b"x" * 10, old: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    os.utime(path, (OLD, OLD) if old else (NOW, NOW))
    return path


class TempFilesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        self.base = Path(folder).resolve()
        self.root = self.base / "Users" / "x" / "Temp"
        self.root.mkdir(parents=True)
        self.location = temp_files.Location("user_temp", (str(self.root),), ("temp", "tmp"))

    def run_location(self, delete: bool, skip_recent: bool = True) -> temp_files.Report:
        return temp_files.process(self.location, delete, skip_recent, now=NOW, protected=set())

    def test_old_files_and_folders_go_recent_ones_stay(self):
        make(self.root / "old.tmp", b"a" * 100)
        make(self.root / "setup" / "part1.bin", b"b" * 50)
        os.utime(self.root / "setup", (OLD, OLD))
        make(self.root / "busy" / "new.log", old=False)  # installation en cours / install in progress
        os.utime(self.root / "busy", (NOW, NOW))
        recent = make(self.root / "fresh.tmp", old=False)
        readonly = make(self.root / "locked.dat", b"c" * 5)
        os.chmod(readonly, stat.S_IREAD)
        os.utime(readonly, (OLD, OLD))
        scan = self.run_location(delete=False)
        self.assertEqual((scan.files, scan.size, scan.recent), (3, 155, 2))
        self.assertTrue((self.root / "old.tmp").exists())  # l'analyse ne supprime rien / the scan deletes nothing
        cleaned = self.run_location(delete=True)
        self.assertEqual((cleaned.files, cleaned.size), (3, 155))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["busy", "fresh.tmp"])
        self.assertTrue(recent.exists())
        self.assertTrue(self.root.is_dir())  # l'emplacement lui-même reste / the location itself stays
        everything = self.run_location(delete=True, skip_recent=False)
        self.assertEqual(everything.files, 2)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_links_inside_are_deleted_never_followed(self):
        outside = make(self.base / "Important" / "keep.docx", b"precious")
        link = self.root / "trap"
        try:
            link.symlink_to(self.base / "Important", target_is_directory=True)
        except OSError:
            self.skipTest("liens symboliques non autorisés / symbolic links not allowed")
        report = self.run_location(delete=True, skip_recent=False)
        self.assertFalse(os.path.lexists(link))  # le lien seul / the link only
        self.assertEqual(outside.read_bytes(), b"precious")
        self.assertEqual(report.size, 0)

    def test_a_folder_swapped_for_a_link_during_the_cleanup_is_left(self):
        make(self.root / "sub" / "a.tmp")
        with patch.object(temp_files, "_inside", return_value=False):  # dossier remplacé entre-temps / folder swapped meanwhile
            report = self.run_location(delete=True)
        self.assertTrue((self.root / "sub" / "a.tmp").exists())
        self.assertGreaterEqual(report.in_use, 1)
        outside = self.base / "Elsewhere"
        outside.mkdir()
        try:
            (self.root / "jump").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("liens symboliques non autorisés / symbolic links not allowed")
        root_real = temp_files._comparable(str(self.root))
        self.assertTrue(temp_files._inside(str(self.root / "sub" / "a.tmp"), root_real))
        self.assertFalse(temp_files._inside(str(self.root / "jump" / "x.tmp"), root_real))

    def test_files_in_use_are_left_and_counted(self):
        make(self.root / "a.tmp")
        make(self.root / "b.tmp")
        real_remove = temp_files._remove_file

        def remove(path):
            if path.endswith("a.tmp"):
                raise PermissionError(path)  # ouvert par un programme / open in a program
            real_remove(path)

        with patch.object(temp_files, "_remove_file", side_effect=remove):
            report = self.run_location(delete=True)
        self.assertEqual((report.files, report.in_use), (1, 1))
        self.assertTrue((self.root / "a.tmp").exists())

    def test_diverted_or_linked_locations_are_refused(self):
        documents = self.base / "Users" / "x" / "Documents"
        make(documents / "thesis.docx")
        diverted = temp_files.Location("user_temp", (str(documents),), ("temp", "tmp"))  # TEMP détourné / diverted TEMP
        report = temp_files.process(diverted, True, False, now=NOW, protected=set())
        self.assertEqual(report.refused, temp_files.UNEXPECTED)
        self.assertTrue((documents / "thesis.docx").exists())
        holder = self.base / "Users" / "x"  # profil dans une « Temp » : refusé / profile inside a "Temp": refused
        protected = {temp_files._comparable(str(holder / "Temp" / "Desktop"))}
        (holder / "Temp" / "Desktop").mkdir()
        self.assertEqual(temp_files.check_root(str(self.root), ("temp",), protected), temp_files.UNEXPECTED)
        self.assertEqual(temp_files.check_root(str(self.base / "nope" / "Temp"), ("temp",), set()), temp_files.MISSING)
        link = self.base / "Link" / "Temp"
        link.parent.mkdir()
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("liens symboliques non autorisés / symbolic links not allowed")
        self.assertEqual(temp_files.check_root(str(link), ("temp",), set()), temp_files.LINK)
        self.assertEqual(temp_files.check_root(str(self.root), ("temp",), set()), "")

    def test_locations_follow_the_environment(self):
        env = {"TEMP": r"C:\Users\x\AppData\Local\Temp", "TMP": r"C:\Users\x\AppData\Local\Temp",
               "LOCALAPPDATA": r"C:\Users\x\AppData\Local", "SYSTEMROOT": r"C:\Windows", "PROGRAMDATA": r"C:\ProgramData"}
        with patch.dict(os.environ, env, clear=False):
            found = {location.key: location for location in temp_files.locations()}
        self.assertEqual(list(found), ["user_temp", "windows_temp", "crash_dumps", "error_reports",
                                       "system_error_reports", "recycle_bin"])
        self.assertEqual(len({os.path.normcase(os.path.abspath(r)) for r in found["user_temp"].roots}),
                         len(found["user_temp"].roots))  # TEMP = TMP : une seule fois / once
        self.assertTrue(found["windows_temp"].admin and found["system_error_reports"].admin)
        self.assertFalse(found["user_temp"].admin)
        self.assertFalse(found["recycle_bin"].default)  # jamais cochée d'office / never checked by default
        self.assertTrue(all(location.default for key, location in found.items() if key != "recycle_bin"))

    def test_only_the_asked_locations_are_cleaned(self):
        calls = []
        with patch.object(temp_files, "locations", return_value=[self.location,
                                                                  temp_files.Location("crash_dumps", (), ("crashdumps",))]), \
                patch.object(temp_files, "process", side_effect=lambda location, delete, *a, **k:
                             calls.append((location.key, delete)) or temp_files.Report(location.key)), \
                patch.object(temp_files, "_protected", return_value=set()):
            temp_files.clean(["crash_dumps"])
            temp_files.scan_all()
        self.assertEqual(calls, [("crash_dumps", True), ("user_temp", False), ("crash_dumps", False)])

    def test_recycle_bin_outside_windows(self):
        with patch.object(temp_files, "is_windows", return_value=False):
            self.assertEqual(temp_files.query_recycle_bin().refused, temp_files.MISSING)
            self.assertEqual(temp_files.empty_recycle_bin().files, 0)


@unittest.skipUnless(sys.platform == "win32", "Win32 réel : Windows uniquement / real Win32: Windows only")
class RealTempFilesTests(unittest.TestCase):
    """Une vraie jonction dans un dossier temporaire factice : supprimée, sa cible intacte.

    A real junction in a dummy temporary folder: deleted, its target untouched.
    """

    def test_a_junction_is_removed_and_its_target_kept(self):
        import _winapi
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "Temp"
            root.mkdir()
            target = make(base / "Windows" / "System32" / "keep.dll", b"system")
            _winapi.CreateJunction(str(target.parent), str(root / "trap"))
            make(root / "old.tmp")
            location = temp_files.Location("user_temp", (str(root),), ("temp",))
            report = temp_files.process(location, True, skip_recent=False, protected=set())
            self.assertFalse(os.path.lexists(root / "trap"))
            self.assertEqual(target.read_bytes(), b"system")
            self.assertFalse((root / "old.tmp").exists())
            self.assertEqual(report.files, 2)

    def test_the_recycle_bin_can_be_queried(self):
        report = temp_files.query_recycle_bin()
        self.assertIn(report.refused, ("", temp_files.DENIED))
        self.assertGreaterEqual(report.files, 0)


if __name__ == "__main__":
    unittest.main()
