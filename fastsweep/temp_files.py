"""Fichiers et dossiers temporaires du PC : analyse (place récupérable) et nettoyage, emplacement par emplacement.

Temporary files and folders of the PC: scan (space to free) and cleanup, location by location.

Sécurité, car le nettoyage peut tourner en administrateur alors que ces dossiers (et les variables TEMP ou
LOCALAPPDATA qui les désignent) sont modifiables sans droits :
Safety, since the cleanup may run as administrator while these folders (and the TEMP or LOCALAPPDATA variables
naming them) can be changed without rights:
- chaque emplacement doit porter le nom attendu (Temp, CrashDumps, WER…) et ne contenir aucun dossier protégé :
  un TEMP détourné vers System32 ou le profil est refusé ;
  each location must bear the expected name (Temp, CrashDumps, WER…) and hold no protected folder: a TEMP
  diverted to System32 or the profile is refused;
- un emplacement qui est lui-même un lien ou une jonction est refusé ; à l'intérieur, liens et jonctions sont
  supprimés eux-mêmes, jamais suivis ;
  a location that is itself a link or junction is refused; inside, links and junctions are deleted themselves,
  never followed;
- juste avant chaque suppression, le dossier de l'élément doit toujours se trouver réellement dans l'emplacement
  (un dossier remplacé par une jonction entre-temps est laissé) ;
  right before each deletion, the item's folder must still really be inside the location (a folder replaced by a
  junction in the meantime is left alone);
- par défaut, rien de modifié ces dernières 24 heures n'est touché (installations ou programmes en cours).
  by default, nothing changed in the last 24 hours is touched (installs or programs in progress).
Les fichiers ouverts par un programme sont laissés et comptés à part. La suppression est définitive (pas de Corbeille).
Files open in a program are left and counted apart. Deletion is permanent (no Recycle Bin).
"""
from __future__ import annotations

import ctypes
import os
import stat
import time
from ctypes import wintypes
from dataclasses import dataclass, field

from .system import is_admin, is_windows, system_dll

RECENT_SECONDS = 24 * 3600
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
RECYCLE_BIN = "recycle_bin"

# Refus d'un emplacement / Reasons a location is refused
MISSING, LINK, UNEXPECTED, DENIED = "missing", "link", "unexpected", "denied"


@dataclass(frozen=True)
class Location:
    key: str
    roots: tuple[str, ...]
    names: tuple[str, ...]  # noms de dossier acceptés / accepted folder names
    admin: bool = False  # droits administrateur nécessaires / administrator rights needed
    default: bool = True  # coché d'office / checked by default


@dataclass
class Report:
    """Résultat d'une analyse (ce qui serait supprimé) ou d'un nettoyage (ce qui l'a été).

    Result of a scan (what would be deleted) or of a cleanup (what was).
    """

    key: str
    files: int = 0
    size: int = 0
    recent: int = 0  # gardés : modifiés il y a moins de 24 h / kept: changed less than 24 h ago
    in_use: int = 0  # gardés : ouverts par un programme ou refusés / kept: open in a program or refused
    refused: str = ""  # emplacement refusé (MISSING, LINK, UNEXPECTED, DENIED) / location refused
    roots: list[str] = field(default_factory=list)  # emplacements réellement parcourus / locations really walked

    def merge(self, other: "Report") -> None:
        self.files += other.files
        self.size += other.size
        self.recent += other.recent
        self.in_use += other.in_use
        self.roots += other.roots


def locations() -> list[Location]:
    """Les emplacements proposés, d'après le PC courant. / The locations offered, for the current PC."""
    env = os.environ.get
    local, system_root, program_data = env("LOCALAPPDATA", ""), env("SYSTEMROOT", r"C:\Windows"), env("PROGRAMDATA", "")
    user_temp = []
    for path in (env("TEMP", ""), env("TMP", ""), os.path.join(local, "Temp") if local else ""):
        if path and os.path.normcase(os.path.abspath(path)) not in {os.path.normcase(os.path.abspath(p)) for p in user_temp}:
            user_temp.append(path)
    wer_system = tuple(os.path.join(program_data, "Microsoft", "Windows", "WER", name)
                       for name in ("ReportArchive", "ReportQueue")) if program_data else ()
    return [
        Location("user_temp", tuple(user_temp), ("temp", "tmp")),
        Location("windows_temp", (os.path.join(system_root, "Temp"),), ("temp",), admin=True),
        Location("crash_dumps", (os.path.join(local, "CrashDumps"),) if local else (), ("crashdumps",)),
        Location("error_reports", (os.path.join(local, "Microsoft", "Windows", "WER"),) if local else (), ("wer",)),
        Location("system_error_reports", wer_system, ("reportarchive", "reportqueue"), admin=True),
        Location(RECYCLE_BIN, (), (), default=False),  # vidée par Windows / emptied by Windows
    ]


# --- Garde-fous / Safeguards -------------------------------------------------------------------------

def _comparable(path: str) -> str:
    return os.path.normcase(os.path.realpath(path)).rstrip("\\/")


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _protected() -> set[str]:
    from .cleanup import protected_folders  # dossiers personnels et des programmes / personal and program folders

    try:
        folders = protected_folders()
    except (OSError, AttributeError, ValueError):
        folders = set()
    env = os.environ.get
    folders |= {_comparable(path) for path in (env("SYSTEMROOT", ""), env("USERPROFILE", ""), env("PROGRAMFILES", ""))
                if path}
    return folders


def check_root(root: str, names: tuple[str, ...], protected: set[str] | None = None) -> str:
    """Chaîne vide si l'emplacement peut être nettoyé, sinon la raison du refus.

    Empty string when the location may be cleaned, otherwise the reason for the refusal.
    """
    try:
        info = os.lstat(root)
    except FileNotFoundError:
        return MISSING
    except OSError:
        return DENIED
    if _is_link(info):
        return LINK
    if not stat.S_ISDIR(info.st_mode):
        return MISSING
    real = _comparable(root)
    if os.path.basename(real).casefold() not in names:
        return UNEXPECTED  # ex. TEMP détourné vers un autre dossier / e.g. TEMP diverted to another folder
    if os.path.dirname(real) == real or len(real.replace("\\", "/").strip("/").split("/")) < 2:
        return UNEXPECTED  # racine d'un disque / drive root
    for folder in protected if protected is not None else _protected():
        # Un dossier protégé à l'intérieur (ex. TEMP = profil) : refusé. / A protected folder inside: refused.
        if folder != real and folder.startswith(real + os.sep):
            return UNEXPECTED
    return ""


def _changed(info: os.stat_result) -> float:
    """Dernière date utile : modification, et création sous Windows (un installateur qui extrait des fichiers garde
    leur ancienne date de modification).

    Latest useful date: modification, and creation on Windows (an installer extracting files keeps their old
    modification date).
    """
    birth = getattr(info, "st_birthtime", None)
    if birth is None and os.name == "nt":
        birth = info.st_ctime  # date de création avant Python 3.12 / creation date before Python 3.12
    return max(info.st_mtime, birth or 0)


def _inside(path: str, root_real: str) -> bool:
    """Le dossier de ``path`` est-il toujours réellement dans l'emplacement ? / Is ``path``'s folder still really inside?"""
    parent = _comparable(os.path.dirname(path))
    return parent == root_real or parent.startswith(root_real + os.sep)


# --- Parcours / Walk ---------------------------------------------------------------------------------

def _remove_file(path: str) -> None:
    try:
        os.remove(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)  # lecture seule / read-only
        os.remove(path)


def _remove_link(path: str) -> None:
    try:
        os.remove(path)
    except (PermissionError, IsADirectoryError):
        os.rmdir(path)  # jonction ou lien de dossier sous Windows : le lien seul / junction or folder link on Windows: the link only


def _walk(directory: str, root_real: str, cutoff: float, report: Report, delete: bool) -> bool:
    """Supprime (ou compte) le contenu de ``directory`` ; vrai s'il ne reste rien dedans.

    Deletes (or counts) ``directory``'s content; true when nothing is left in it.
    """
    try:
        with os.scandir(directory) as iterator:
            entries = list(iterator)
    except OSError:
        report.in_use += 1
        return False
    empty = True
    for entry in entries:
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            report.in_use += 1
            empty = False
            continue
        recent = cutoff and _changed(info) > cutoff
        if _is_link(info) or not stat.S_ISDIR(info.st_mode):
            if recent:
                report.recent += 1
                empty = False
                continue
            size = 0 if _is_link(info) else info.st_size
            if delete:
                try:
                    if not _inside(entry.path, root_real):
                        raise PermissionError(entry.path)  # dossier remplacé par un lien / folder replaced by a link
                    (_remove_link if _is_link(info) else _remove_file)(entry.path)
                except OSError:
                    report.in_use += 1
                    empty = False
                    continue
            report.files += 1
            report.size += size
            continue
        # Dossier réel : vidé d'abord, puis supprimé s'il est vide et ancien.
        # Real folder: emptied first, then deleted when empty and old.
        if not _walk(entry.path, root_real, cutoff, report, delete) or recent:
            empty = False
            continue
        if delete:
            try:
                if not _inside(entry.path, root_real):
                    raise PermissionError(entry.path)
                os.rmdir(entry.path)
            except OSError:
                empty = False
    return empty


def process(location: Location, delete: bool, skip_recent: bool = True, now: float | None = None,
            protected: set[str] | None = None) -> Report:
    """Analyse (``delete`` faux) ou nettoie un emplacement ; l'emplacement lui-même n'est jamais supprimé.

    Scans (``delete`` false) or cleans a location; the location itself is never deleted.
    """
    if location.key == RECYCLE_BIN:
        return empty_recycle_bin() if delete else query_recycle_bin()
    report = Report(location.key)
    cutoff = (now if now is not None else time.time()) - RECENT_SECONDS if skip_recent else 0
    refusals = []
    for root in location.roots:
        reason = check_root(root, location.names, protected)
        if reason:
            refusals.append(reason)
            continue
        part = Report(location.key, roots=[root])
        root_real = _comparable(root)
        try:
            os.listdir(root)
        except OSError:
            refusals.append(DENIED)
            continue
        _walk(root, root_real, cutoff, part, delete)
        report.merge(part)
    if not report.roots and refusals:
        # Le refus le plus parlant : lien ou dossier inattendu avant l'accès refusé, puis l'absence.
        # The most telling refusal: link or unexpected folder before access denied, then missing.
        report.refused = min(refusals, key=[LINK, UNEXPECTED, DENIED, MISSING].index)
    elif not location.roots:
        report.refused = MISSING
    return report


def scan_all(skip_recent: bool = True) -> list[Report]:
    protected = _protected()
    return [process(location, False, skip_recent, protected=protected) for location in locations()]


def clean(keys: list[str], skip_recent: bool = True) -> list[Report]:
    protected = _protected()
    return [process(location, True, skip_recent, protected=protected) for location in locations()
            if location.key in keys]


def location_available(location: Location) -> bool:
    """Les emplacements de Windows demandent les droits administrateur. / Windows locations need administrator rights."""
    return not location.admin or is_admin()


# --- Corbeille / Recycle Bin -------------------------------------------------------------------------

class _QueryInfo(ctypes.Structure):
    # Alignement naturel en 64 bits, compacté en 32 bits (shellapi.h). / Natural alignment in 64-bit, packed in 32-bit.
    _pack_ = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


SHERB_NOCONFIRMATION, SHERB_NOPROGRESSUI, SHERB_NOSOUND = 0x1, 0x2, 0x4


def _shell32():
    shell32 = system_dll("shell32")
    shell32.SHQueryRecycleBinW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(_QueryInfo))
    shell32.SHQueryRecycleBinW.restype = ctypes.c_long
    shell32.SHEmptyRecycleBinW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD)
    shell32.SHEmptyRecycleBinW.restype = ctypes.c_long
    return shell32


def query_recycle_bin() -> Report:
    report = Report(RECYCLE_BIN)
    if not is_windows():
        report.refused = MISSING
        return report
    info = _QueryInfo(ctypes.sizeof(_QueryInfo), 0, 0)
    if _shell32().SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        report.refused = DENIED
        return report
    report.files, report.size = int(info.i64NumItems), int(info.i64Size)
    return report


def empty_recycle_bin() -> Report:
    """Vide la Corbeille de tous les disques, sans demande de Windows (FastSweep a déjà confirmé).

    Empties the Recycle Bin of every drive, without Windows' prompt (FastSweep already confirmed).
    """
    before = query_recycle_bin()
    if before.refused or not before.files:
        return Report(RECYCLE_BIN, refused=before.refused)
    flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    result = _shell32().SHEmptyRecycleBinW(None, None, flags)
    after = query_recycle_bin()
    report = Report(RECYCLE_BIN, files=max(before.files - after.files, 0), size=max(before.size - after.size, 0))
    if result != 0 and not report.files:
        report.refused = DENIED
    report.in_use = after.files
    return report
