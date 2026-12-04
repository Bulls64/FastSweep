<p align="center">
  <img src="docs/logo.png" alt="FastSweep logo" width="96" height="96">
</p>

<h1 align="center">FastSweep</h1>

<p align="center">
  A careful uninstall manager for Windows, with a WinUI 3 look.<br>
  <a href="#english">English</a> · <a href="#français">Français</a>
</p>

<p align="center">
  <a href="https://github.com/Bulls64/FastSweep/actions/workflows/python-app.yml"><img alt="Tests" src="https://github.com/Bulls64/FastSweep/actions/workflows/python-app.yml/badge.svg"></a>
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0067C0">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
  <img alt="PySide6" src="https://img.shields.io/badge/Qt-PySide6-41CD52">
  <img alt="Version 1.1.0" src="https://img.shields.io/badge/version-1.1.0-8B7CFF">
</p>

---

## English

FastSweep lists the desktop programs and Microsoft Store apps installed on your PC, uninstalls one or several of them in a row, then helps you clean up what they leave behind. It can also close the applications open on your desktop in one click. Every risky step is backed up, confirmed, or reversible.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/apps-dark-en.png">
  <img alt="FastSweep main window: desktop apps with checkboxes" src="docs/screenshots/apps-light-en.png">
</picture>

### Features

**Inventory**
- Desktop programs read from the registry (per-user and machine-wide, 64- and 32-bit) and Microsoft Store apps shown under their readable names. System packages that cannot be removed are hidden.
- Search by name, publisher, version, folder or package ID, filter by publisher, and sort by any column.
- Estimated size for each app: the value Windows stores when there is one, otherwise the size of the install folder, computed in the background.

**Uninstalling**
- Check several apps and uninstall them in a row, with a progress window. Pending steps can be cancelled at any time.
- An optional restore point is taken before the first change. FastSweep checks that Windows really created it, and stops if it did not.
- **Silent mode**: uninstall without clicking through wizards, using the silent command the program provides or Windows Installer passive mode. Programs without one keep their usual wizard.
- Uninstallers that need administrator rights get the UAC prompt instead of failing.
- FastSweep follows the uninstaller and the processes it starts, then refreshes the list once they are all closed. It also flags MSI codes that ask for a restart.

**Leftover cleanup**
- Registry: matching keys are sorted by confidence. Close matches stay unchecked. Every key is exported to a `.reg` file before deletion, and nothing is deleted if one export fails.
- Files: a shallow scan of the usual folders (AppData, `AppData\Local\Programs`, ProgramData, Program Files, Start menu shortcuts). The items you pick go to the Recycle Bin, never straight to deletion.
- **Automatic leftover scan**: right after an uninstall, or once for a whole queue, FastSweep looks for registry keys and files without asking first. Nothing is deleted until you check it and confirm.
- A saved `.reg` file can be imported back from the sidebar.

**Open applications** (from [CloseAllPython](https://github.com/Bulls64/CloseAllPython))
- A dedicated page lists the windows you see in Alt+Tab, one row per application (icon, windows, memory, PID), with search and checkboxes.
- Close the checked applications, or all of them. Closing is **forced and instant** by default (unsaved data is lost); a **graceful** mode in Settings asks each application to close so it can offer to save, then offers to force those still open after the delay you choose.
- Windows stays usable: shell processes (Explorer, TextInputHost…) are never closed, and each process is checked against its creation time before acting, so a reused PID is never stopped.
- **Close folders** closes every File Explorer window while the desktop and taskbar keep running; **Restart File Explorer** brings back a frozen taskbar. As administrator, FastSweep lets Windows restart it with your normal rights and never starts it itself.
- **“Close all” shortcut**: a button in Settings creates a “Close all (FastSweep)” desktop shortcut (`--close-all` argument). A double-click closes every open application with the closing mode and confirmation set in Settings, without opening FastSweep's window, records it in the history, then FastSweep quits. If FastSweep is already open, it does the job and stays as it was.
- Before an uninstall, FastSweep offers to close the programs still running from the app's folder, which often make uninstallers fail or leave locked files (can be turned off).

**Background processes** (from [CloseAllPython](https://github.com/Bulls64/CloseAllPython))
- The **Background** page lists the 20 processes without any window that use the most memory (private working set, the Task Manager's "Memory" column), with their rank, a bar relative to the largest, PID and location, plus how many background processes there are and their total memory.
- Helper processes started by an application that has a window (a browser's, Steam's) stay with it. Windows processes are hidden unless you check *Include Windows processes*; they are then marked "Windows".
- The list is read in one system call that opens no process, so it works without administrator rights.
- Check processes (or select them) to **End** them (stopped at once) or **Restart** them: FastSweep reads each one's original command line first, stops it, then starts it again with the same arguments; identical helper instances are started only once. As administrator, a process that ran with normal rights is never restarted elevated (it goes through File Explorer, which only works without arguments; otherwise FastSweep says so and leaves it running). Windows processes have a lock and can be neither ended nor restarted. Both actions are confirmed (setting shared with *Open applications*) and kept in the history; `Del` ends the checked processes.
- A **Task Manager** button opens the Windows Task Manager.

**Temporary files**
- The **Temporary files** page shows, for each location, how many items it holds and the space they take: your account's TEMP folder, Windows' Temp folder, crash dumps, error reports (yours and Windows') and the Recycle Bin.
- Check the locations to clean (all but the Recycle Bin are checked by default), then **Clean**: files are deleted permanently, after confirmation, and the cleanup is kept in the history; `Del` does the same.
- Files a program still uses are left and counted apart; by default, so is everything changed in the last 24 hours (installs or programs in progress), which *Skip files less than 24 h old* turns off.
- Windows' locations need administrator rights. Safety, since these folders (and the TEMP variable) can be changed without rights: each location must bear its expected name and hold no personal or program folder (a TEMP diverted to System32 or the profile is refused), links and junctions inside are deleted themselves and never followed, and right before each deletion the item must still really be inside the location.

**Restore points**
- A dedicated page lists the system restore points, newest first, with search and checkboxes.
- Delete the points you no longer need, or create a new one.
- **Rule-based cleanup**: delete every point older than N days, or keep only the N most recent, with a preview of what will go. The last rule is remembered.
- The most recent point is always protected: it has no checkbox, and FastSweep reads the list again right before deleting so it can never be removed.

**Interface**
- WinUI 3 style, light and dark themes, English and French.
- **Compact mode** (`Ctrl+Shift+M`, top bar button or Settings): a smaller window with an icon-only sidebar, tighter rows and the main actions next to the search box. It is remembered for the next launch.
- **One instance at a time**: launching FastSweep while it is already running brings the open window back (or the mini mode window, from the "Mini mode" shortcut) instead of starting a second copy.
- **Beta features** (Settings, off by default): features still being tested, which may change or disappear. For now:
  - **Mini mode** (beta): FastSweep's icon stays in the notification area. A click opens a small window above the clock, which can be minimized or closed (FastSweep keeps running) and reopens where it was left, with the five open applications using the most memory (✕ closes one), "Close all", Explorer / Restore point / History shortcuts and a search that uninstalls installed applications. Closing the window puts FastSweep there (a "Mini mode" button in the sidebar does it too); "Quit" in the icon's right-click menu stops it. Every action follows the usual settings (closing mode, confirmation, history). Two options: **Start in mini mode** (FastSweep opens the mini mode window instead of the main window) and **Desktop shortcut**, which creates a "FastSweep (mini mode)" shortcut that opens FastSweep straight in mini mode (`--mini` argument).
- **Search palette** (`Ctrl+K`, or `Win+Shift+U` from anywhere in Windows, even while FastSweep is minimized): one floating search box for desktop programs, Store apps and open applications. `Enter` uninstalls or closes, `Ctrl+Enter` adds a program to the queue or removes it, `→` shows details, `Tab` changes the filter, `Esc` hides it. Actions go through the main window, with the same confirmations and history as the pages. The global shortcut can be turned off in Settings.
- Acrylic translucency on Windows 11 22H2 and later, with a **background opacity** slider in Settings (0% shows the most of what is behind, 100% makes backgrounds solid; text stays sharp). Older versions keep the same colors on opaque backgrounds.
- A **Settings** page groups theme, language, background opacity, compact mode, the palette shortcut, closing options, updates and the About section.
- A **What's new** window lists the latest GitHub release notes (date, compact, in the interface language). It opens once on the first start of a new version (can be turned off) and on demand from Settings; if that release is not installed yet, it offers the update.
- **Updates from GitHub**: FastSweep checks the latest release at startup (can be turned off), or on demand from Settings; the Settings entry lights up when a new version is available. It shows what's new, downloads the executable for the PC's processor (x64 or ARM64), verifies it (size, SHA-256 checksum, file type and processor, GitHub address), swaps it in and restarts. The old version is put back if anything fails. An optional setting installs updates automatically, without asking.
- Local history of every operation, which can be exported to JSON.
- Uninstall options (restore point, silent mode, automatic scan) are remembered between sessions.
- An About section in Settings with the version, license, repository link, a shortcut to report a problem, and a **Copy details** button that puts the version and environment (Windows, Python, Qt) on the clipboard, ready to paste into an issue.

### Screenshots

| | |
| :---: | :---: |
| <img src="docs/screenshots/restore-points-light-en.png" alt="Restore points page" width="420"> | <img src="docs/screenshots/rule-dark-en.png" alt="Rule-based cleanup" width="420"> |
| Restore points, newest one protected | Rule-based cleanup with preview |
| <img src="docs/screenshots/queue-dark-en.png" alt="Uninstall queue" width="420"> | <img src="docs/screenshots/leftovers-dark-en.png" alt="Registry leftovers" width="420"> |
| Uninstall queue in silent mode | Registry leftovers, sorted by confidence |
| <img src="docs/screenshots/update-dark-en.png" alt="Update window" width="420"> | <img src="docs/screenshots/update-progress-dark-en.png" alt="Update download" width="420"> |
| Update available, with release notes | Verified download before installing |
| <img src="docs/screenshots/settings-dark-en.png" alt="Settings page" width="420"> | <img src="docs/screenshots/about-dark-en.png" alt="About window" width="420"> |
| Settings, with the background opacity slider | About section, at the bottom of Settings |

### Requirements

- Windows 10 or 11 on x64 PCs, Windows 11 on ARM PCs
- Python 3.10 or later (to run from source)
- Administrator rights for restore points and machine-wide registry keys. The **Relaunch as administrator** button shows the UAC prompt.
- System Protection turned on, for restore points

### Download

Each [release](https://github.com/Bulls64/FastSweep/releases) offers two ways to get FastSweep:

- **Installer** (`FastSweep-Setup.exe`): at the start it asks whether to install FastSweep **for all users** (in Program Files, administrator rights needed; nobody can then change the exe without these rights) or **for you only** (in `%LOCALAPPDATA%\Programs`, no rights needed). It adds a Start menu shortcut (desktop one optional), an entry in Installed apps, and installs the native version on Windows on ARM PCs. Updates download the new installer and run it silently in the same mode, then restart FastSweep. Uninstalling keeps your settings, history and registry backups unless you choose to delete them.
- **Portable executables**: `FastSweep.exe` for usual PCs (x64) and `FastSweep-arm64.exe`, native for Windows on ARM PCs (Snapdragon…). Download the one for your PC and run it, no installation. On an ARM PC, the x64 version also works, emulated, and switches to the native version at its next update. A portable copy replaces itself when it updates, so it needs write access to its folder.

Either way, FastSweep updates itself from these releases (see **Updates from GitHub** above). A copy run from source reports new versions but does not install them.

### Running from source

```powershell
git clone https://github.com/Bulls64/FastSweep.git
cd FastSweep
py -m pip install -r requirements.txt
py main.py
```

### Building the executable

Run `build.bat` by double-clicking it or from a terminal. It checks Python, installs the dependencies and PyInstaller if needed, runs the tests, then builds `dist\FastSweep.exe`. Use `build.bat --sans-tests` to skip the tests. The exe takes the architecture of the Python used: an ARM64 Python (3.11 or later) on a Windows on ARM PC builds a native ARM64 exe.

`build.ps1` does the same thing (`-SansTests` to skip the tests). If PowerShell refuses to run it because it is not signed, use `build.bat` or `powershell -ExecutionPolicy Bypass -File .\build.ps1`.

The installer is built with [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 or later: after `build.bat`, run `build-installer.bat`: it builds `dist\FastSweep-Setup.exe` from `dist\FastSweep.exe` and takes the version from `fastsweep/__init__.py`. Without `FastSweep-arm64.exe` in `dist` (a local build), the installer puts the x64 version on every PC; the one attached to releases holds both. The release workflow does it on GitHub and tries the installer for real (`installer\test-installer.ps1`) before attaching it.

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| `Ctrl+F` | Search |
| `Ctrl+K` | Open the search palette |
| `Win+Shift+U` | Open the search palette from any application (can be turned off in Settings) |
| `Ctrl+Shift+M` | Compact mode on or off |
| `F5` | Refresh the current page |
| `Space` | Check or uncheck the selected rows |
| `Del` | Uninstall the checked apps, close the checked open applications, or delete the checked restore points |

### Where FastSweep keeps its data

| What | Where |
| --- | --- |
| Registry backups (`.reg` + `manifest.json`) | `%LOCALAPPDATA%\FastSweep\RegistryBackups` |
| Operation history | `%LOCALAPPDATA%\FastSweep\history.json` |

### Tests

```powershell
py -m unittest discover -s tests -v
```

### Project layout

| Path | Role |
| --- | --- |
| `main.py` | Entry point |
| `fastsweep/inventory.py` | Registry and Store inventory, icons, sizes |
| `fastsweep/uninstall.py` | Uninstallers, UAC fallback, process tracking, restore point creation |
| `fastsweep/cleanup.py` | Registry and file leftovers, backups, Recycle Bin |
| `fastsweep/restore_points.py` | Listing and deleting restore points, protection of the newest |
| `fastsweep/processes.py`, `winproc.py` | Open windows and applications, forced or graceful closing, File Explorer (Win32 via ctypes) |
| `fastsweep/temp_files.py` | Temporary files: locations, safeguards, scan and cleanup, Recycle Bin |
| `fastsweep/updater.py`, `update_ui.py` | Update from GitHub releases: lookup, verified download, executable swap; update window |
| `fastsweep/about.py` | About section of Settings |
| `fastsweep/settings_page.py` | Settings page |
| `fastsweep/palette.py` | Search palette and its global shortcut |
| `fastsweep/window.py`, `open_apps_page.py`, `background_page.py`, `temp_page.py`, `restore_page.py`, `dialogs.py` | Interface |
| `fastsweep/widgets.py`, `theme.py`, `glyphs.py`, `backdrop.py` | WinUI components, themes, icons, Acrylic |
| `fastsweep/i18n.py` | English and French texts |
| `tests/` | Unit and interface tests |

### License

FastSweep is released under the [MIT License](LICENSE).

---

## Français

FastSweep liste les programmes classiques et les applications Microsoft Store installés sur votre PC, en désinstalle un ou plusieurs à la suite, puis vous aide à nettoyer ce qu'ils laissent derrière eux. Il peut aussi fermer en un clic les applications ouvertes sur votre bureau. Chaque étape risquée est sauvegardée, confirmée ou réversible.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/apps-dark-fr.png">
  <img alt="Fenêtre principale de FastSweep : applications classiques avec cases à cocher" src="docs/screenshots/apps-light-fr.png">
</picture>

### Fonctions

**Inventaire**
- Programmes classiques lus dans le registre (par utilisateur et pour tout l'ordinateur, en 64 et 32 bits) et applications Microsoft Store affichées sous leur nom lisible. Les packages système non supprimables sont masqués.
- Recherche par nom, éditeur, version, dossier ou identifiant de package, filtre par éditeur et tri sur toutes les colonnes.
- Taille estimée de chaque application : la valeur enregistrée par Windows quand elle existe, sinon la taille du dossier d'installation, calculée en arrière-plan.

**Désinstallation**
- Cochez plusieurs applications et désinstallez-les à la suite, avec une fenêtre de progression. Les étapes en attente peuvent être annulées à tout moment.
- Un point de restauration facultatif est créé avant la première modification. FastSweep vérifie que Windows l'a vraiment créé et s'arrête sinon.
- **Mode silencieux** : désinstallez sans cliquer dans les assistants, grâce à la commande silencieuse fournie par le programme ou au mode passif de Windows Installer. Les programmes qui n'en ont pas gardent leur assistant habituel.
- Les désinstalleurs qui exigent les droits administrateur affichent l'invite UAC au lieu d'échouer.
- FastSweep suit le désinstalleur et les processus qu'il lance, puis actualise la liste une fois qu'ils sont tous fermés. Il signale aussi les codes MSI qui demandent un redémarrage.

**Nettoyage des résidus**
- Registre : les clés correspondantes sont classées par confiance, et les noms seulement proches restent décochés. Chaque clé est exportée dans un fichier `.reg` avant suppression, et rien n'est supprimé si un export échoue.
- Fichiers : analyse peu profonde des dossiers habituels (AppData, `AppData\Local\Programs`, ProgramData, Program Files, raccourcis du menu Démarrer). Les éléments choisis vont dans la Corbeille, jamais directement à la suppression.
- **Analyse automatique des résidus** : juste après une désinstallation, ou une seule fois pour toute une file, FastSweep cherche les clés de registre et les fichiers sans poser de question. Rien n'est supprimé tant que vous ne l'avez pas coché et confirmé.
- Un fichier `.reg` sauvegardé peut être réimporté depuis le volet latéral.

**Applications ouvertes** (reprises de [CloseAllPython](https://github.com/Bulls64/CloseAllPython))
- Une page dédiée liste les fenêtres visibles dans Alt+Tab, une ligne par application (icône, fenêtres, mémoire, PID), avec recherche et cases à cocher.
- Fermez les applications cochées, ou toutes. La fermeture est **forcée et instantanée** par défaut (les données non enregistrées sont perdues) ; un mode **doux**, dans les Réglages, demande à chaque application de se fermer pour qu'elle puisse proposer d'enregistrer, puis propose de forcer celles encore ouvertes après le délai choisi.
- Windows reste utilisable : les processus du shell (Explorateur, TextInputHost…) ne sont jamais fermés, et chaque processus est vérifié par son heure de création avant d'agir, pour ne jamais arrêter un PID réutilisé.
- **Fermer les dossiers** ferme toutes les fenêtres de l'Explorateur sans toucher au bureau ni à la barre des tâches ; **Redémarrer l'Explorateur** fait revenir une barre des tâches figée. En administrateur, FastSweep laisse Windows le relancer avec vos droits normaux et ne le lance jamais lui-même.
- **Raccourci « Tout fermer »** : un bouton des Réglages crée sur le bureau un raccourci « Tout fermer (FastSweep) » (argument `--close-all`). Un double-clic ferme toutes les applications ouvertes avec le mode de fermeture et la confirmation choisis dans les Réglages, sans ouvrir la fenêtre de FastSweep, l'inscrit dans l'historique, puis FastSweep quitte. Si FastSweep est déjà ouvert, il fait le travail et reste comme il était.
- Avant une désinstallation, FastSweep propose de fermer les programmes qui tournent encore depuis le dossier de l'application ; ils font souvent échouer les désinstalleurs ou laissent des fichiers verrouillés (désactivable).

**Processus en arrière-plan** (repris de [CloseAllPython](https://github.com/Bulls64/CloseAllPython))
- La page **Arrière-plan** liste les 20 processus sans aucune fenêtre qui utilisent le plus de mémoire (jeu de travail privé, la colonne « Mémoire » du Gestionnaire des tâches), avec leur rang, une barre relative au plus gros, le PID et l'emplacement, ainsi que le nombre de processus en arrière-plan et leur mémoire totale.
- Les processus annexes lancés par une application qui a une fenêtre (ceux d'un navigateur, de Steam) restent avec elle. Les processus de Windows sont masqués sauf si vous cochez *Inclure les processus de Windows* ; ils sont alors signalés « Windows ».
- La liste est lue d'un seul appel système qui n'ouvre aucun processus : elle fonctionne sans droits administrateur.
- Cochez des processus (ou sélectionnez-les) pour les **Terminer** (arrêtés aussitôt) ou les **Redémarrer** : FastSweep lit d'abord la ligne de commande d'origine de chacun, l'arrête, puis le relance avec les mêmes arguments ; des instances annexes identiques ne sont relancées qu'une fois. En administrateur, un processus qui tournait avec les droits normaux n'est jamais relancé en administrateur (il passe par l'Explorateur, ce qui ne marche que sans arguments ; sinon FastSweep le signale et le laisse tourner). Les processus de Windows ont un cadenas et ne peuvent être ni terminés ni redémarrés. Les deux actions sont confirmées (réglage commun avec *Applications ouvertes*) et notées dans l'historique ; `Suppr` termine les processus cochés.
- Un bouton **Gestionnaire des tâches** ouvre celui de Windows.

**Fichiers temporaires**
- La page **Fichiers temporaires** indique, pour chaque emplacement, le nombre d'éléments et la place qu'ils occupent : dossier TEMP de votre compte, dossier Temp de Windows, vidages après plantage, rapports d'erreurs (les vôtres et ceux de Windows) et Corbeille.
- Cochez les emplacements à nettoyer (tous sauf la Corbeille le sont d'office), puis **Nettoyer** : les fichiers sont supprimés définitivement, après confirmation, et le nettoyage est noté dans l'historique ; `Suppr` fait de même.
- Les fichiers encore utilisés par un programme sont laissés et comptés à part ; par défaut, tout ce qui a été modifié ces dernières 24 heures aussi (installations ou programmes en cours), ce que désactive *Ignorer les fichiers de moins de 24 h*.
- Les emplacements de Windows demandent les droits administrateur. Sécurité, puisque ces dossiers (et la variable TEMP) se modifient sans droits : chaque emplacement doit porter le nom attendu et ne contenir aucun dossier personnel ou de programmes (un TEMP détourné vers System32 ou le profil est refusé), les liens et jonctions qu'il contient sont supprimés eux-mêmes sans jamais être suivis, et juste avant chaque suppression l'élément doit toujours se trouver réellement dans l'emplacement.

**Points de restauration**
- Une page dédiée liste les points de restauration du système, du plus récent au plus ancien, avec recherche et cases à cocher.
- Supprimez les points dont vous n'avez plus besoin, ou créez-en un nouveau.
- **Nettoyage par règle** : supprimez tous les points de plus de N jours, ou ne gardez que les N plus récents, avec un aperçu de ce qui partira. La dernière règle est mémorisée.
- Le point le plus récent est toujours protégé : il n'a pas de case, et FastSweep relit la liste juste avant de supprimer pour qu'il ne puisse jamais être effacé.

**Interface**
- Style WinUI 3, thèmes clair et sombre, français et anglais.
- **Mode compact** (`Ctrl+Maj+M`, bouton de la barre du haut ou Réglages) : une fenêtre plus petite, avec un volet réduit aux icônes, des lignes resserrées et les actions principales à côté de la recherche. Il est mémorisé pour le prochain lancement.
- **Une seule instance à la fois** : relancer FastSweep alors qu'il tourne déjà ramène la fenêtre ouverte (ou la fenêtre du mode mini, depuis le raccourci « Mode mini ») au lieu d'en démarrer une seconde copie.
- **Fonctionnalités bêta** (Réglages, désactivées par défaut) : des fonctionnalités encore en test, qui peuvent changer ou disparaître. Pour l'instant :
  - **Mode mini** (bêta) : l'icône de FastSweep reste dans la zone de notification. Un clic ouvre une petite fenêtre au-dessus de l'horloge, que l'on peut réduire ou fermer (FastSweep continue) et qui revient là où on l'a laissée, avec les cinq applications ouvertes qui utilisent le plus de mémoire (✕ en ferme une), « Tout fermer », les raccourcis Explorateur, Point de restauration et Historique, et une recherche qui désinstalle les applications installées. Fermer la fenêtre range FastSweep là (le bouton « Mode mini » du volet aussi) ; « Quitter » dans le menu du clic droit sur l'icône l'arrête. Chaque action suit les réglages habituels (mode de fermeture, confirmation, historique). Deux options : **Démarrer en mode mini** (FastSweep ouvre la fenêtre du mode mini au lieu de la fenêtre principale) et **Raccourci sur le bureau**, qui crée un raccourci « FastSweep (mode mini) » ouvrant FastSweep directement en mode mini (argument `--mini`).
- **Palette de recherche** (`Ctrl+K`, ou `Win+Maj+U` depuis n'importe où dans Windows, même FastSweep réduit) : une seule recherche flottante pour les programmes classiques, les applications du Store et les applications ouvertes. `Entrée` désinstalle ou ferme, `Ctrl+Entrée` ajoute un programme à la file ou l'en retire, `→` affiche les détails, `Tab` change de filtre, `Échap` la masque. Les actions passent par la fenêtre principale, avec les mêmes confirmations et le même historique que les pages. Le raccourci global se désactive dans les Réglages.
- Transparence Acrylic sous Windows 11 22H2 et plus récent, avec un curseur **d'opacité des fonds** dans les Réglages (0 % laisse le plus voir l'arrière-plan, 100 % rend les fonds pleins ; le texte reste net). Les versions plus anciennes gardent les mêmes couleurs sur des fonds opaques.
- Une page **Réglages** regroupe le thème, la langue, l'opacité des fonds, le mode compact, le raccourci de la palette, les options de fermeture, les mises à jour et la section « À propos ».
- Une fenêtre **Nouveautés** liste les notes de la dernière release GitHub (date, rendu compact, langue de l'interface). Elle s'ouvre une fois au premier démarrage d'une nouvelle version (désactivable) et à la demande depuis les Réglages ; si cette release n'est pas encore installée, elle propose la mise à jour.
- **Mises à jour depuis GitHub** : FastSweep cherche la dernière release au démarrage (désactivable) ou à la demande depuis les Réglages ; l'entrée « Réglages » s'allume quand une nouvelle version est disponible. Il affiche les nouveautés, télécharge l'exécutable adapté au processeur du PC (x64 ou ARM64), le vérifie (taille, somme SHA-256, type de fichier et processeur, adresse GitHub), le remplace et se relance. L'ancienne version est remise en place si quelque chose échoue. Un réglage facultatif installe les mises à jour automatiquement, sans rien demander.
- Historique local de toutes les opérations, exportable en JSON.
- Les options de désinstallation (point de restauration, mode silencieux, analyse automatique) sont mémorisées d'une session à l'autre.
- Une section « À propos » dans les Réglages, avec la version, la licence, le lien vers le dépôt, un raccourci pour signaler un problème et un bouton **Copier les informations** qui place la version et l'environnement (Windows, Python, Qt) dans le presse-papiers, prêts à coller dans un ticket.

### Captures d'écran

| | |
| :---: | :---: |
| <img src="docs/screenshots/restore-points-light-fr.png" alt="Page des points de restauration" width="420"> | <img src="docs/screenshots/rule-dark-fr.png" alt="Nettoyage par règle" width="420"> |
| Points de restauration, le plus récent protégé | Nettoyage par règle avec aperçu |
| <img src="docs/screenshots/queue-dark-fr.png" alt="File de désinstallation" width="420"> | <img src="docs/screenshots/leftovers-dark-fr.png" alt="Résidus de registre" width="420"> |
| File de désinstallation en mode silencieux | Résidus de registre classés par confiance |
| <img src="docs/screenshots/update-dark-fr.png" alt="Fenêtre de mise à jour" width="420"> | <img src="docs/screenshots/update-progress-dark-fr.png" alt="Téléchargement de la mise à jour" width="420"> |
| Mise à jour disponible, avec les nouveautés | Téléchargement vérifié avant installation |
| <img src="docs/screenshots/settings-dark-fr.png" alt="Page Réglages" width="420"> | <img src="docs/screenshots/about-dark-fr.png" alt="Fenêtre À propos" width="420"> |
| Réglages, avec le curseur d'opacité des fonds | Section « À propos », en bas des Réglages |

### Configuration requise

- Windows 10 ou 11 sur PC x64, Windows 11 sur PC ARM
- Python 3.10 ou plus récent (pour lancer depuis les sources)
- Droits administrateur pour les points de restauration et les clés de registre de l'ordinateur. Le bouton **Relancer en administrateur** affiche l'invite UAC.
- Protection du système activée, pour les points de restauration

### Téléchargement

Chaque [release](https://github.com/Bulls64/FastSweep/releases) propose deux façons d'obtenir FastSweep :

- **Installateur** (`FastSweep-Setup.exe`) : au début, il demande s'il faut installer FastSweep **pour tous les utilisateurs** (dans Program Files, droits administrateur nécessaires ; personne ne peut ensuite modifier l'exe sans ces droits) ou **pour vous seulement** (dans `%LOCALAPPDATA%\Programs`, sans droits). Il ajoute un raccourci dans le menu Démarrer (et sur le bureau en option), une entrée dans les Applications installées, et installe la version native sur les PC Windows sur ARM. Les mises à jour téléchargent le nouvel installateur et le lancent en silence dans le même mode, puis relancent FastSweep. La désinstallation garde vos réglages, l'historique et les sauvegardes du registre, sauf si vous choisissez de les supprimer.
- **Exécutables portables** : `FastSweep.exe` pour les PC courants (x64) et `FastSweep-arm64.exe`, natif pour les PC Windows sur ARM (Snapdragon…). Téléchargez celui de votre PC et lancez-le, sans installation. Sur un PC ARM, la version x64 fonctionne aussi, en émulation, et passe à la version native à sa prochaine mise à jour. Une copie portable se remplace elle-même lors d'une mise à jour : elle demande l'accès en écriture à son dossier.

Dans les deux cas, FastSweep se met à jour tout seul depuis ces releases (voir **Mises à jour depuis GitHub** ci-dessus). Une copie lancée depuis les sources signale les nouvelles versions sans les installer.

### Lancer depuis les sources

```powershell
git clone https://github.com/Bulls64/FastSweep.git
cd FastSweep
py -m pip install -r requirements.txt
py main.py
```

### Construire l'exécutable

Lancez `build.bat`, par double-clic ou dans un terminal. Il vérifie Python, installe au besoin les dépendances et PyInstaller, lance les tests, puis construit `dist\FastSweep.exe`. `build.bat --sans-tests` saute les tests. L'exe prend l'architecture du Python utilisé : un Python ARM64 (3.11 ou plus) sur un PC Windows sur ARM construit un exe ARM64 natif.

`build.ps1` fait la même chose (`-SansTests` pour sauter les tests). Si PowerShell refuse de le lancer parce qu'il n'est pas signé, utilisez `build.bat` ou `powershell -ExecutionPolicy Bypass -File .\build.ps1`.

L'installateur se construit avec [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 ou plus récent : après `build.bat`, lancez `build-installer.bat` : il construit `dist\FastSweep-Setup.exe` à partir de `dist\FastSweep.exe` et prend la version dans `fastsweep/__init__.py`. Sans `FastSweep-arm64.exe` dans `dist` (cas d'un build local), l'installateur pose la version x64 sur tous les PC ; celui joint aux releases contient les deux. Le workflow de release le fait sur GitHub et essaie vraiment l'installateur (`installer\test-installer.ps1`) avant de le joindre.

### Raccourcis clavier

| Touche | Action |
| --- | --- |
| `Ctrl+F` | Rechercher |
| `Ctrl+K` | Ouvrir la palette de recherche |
| `Win+Maj+U` | Ouvrir la palette de recherche depuis n'importe quelle application (désactivable dans les Réglages) |
| `Ctrl+Maj+M` | Activer ou quitter le mode compact |
| `F5` | Actualiser la page affichée |
| `Espace` | Cocher ou décocher les lignes sélectionnées |
| `Suppr` | Désinstaller les applications cochées, fermer les applications ouvertes cochées, ou supprimer les points de restauration cochés |

### Où FastSweep range ses données

| Quoi | Où |
| --- | --- |
| Sauvegardes du registre (`.reg` + `manifest.json`) | `%LOCALAPPDATA%\FastSweep\RegistryBackups` |
| Historique des opérations | `%LOCALAPPDATA%\FastSweep\history.json` |

### Tests

```powershell
py -m unittest discover -s tests -v
```

### Organisation du code

| Chemin | Rôle |
| --- | --- |
| `main.py` | Point d'entrée |
| `fastsweep/inventory.py` | Inventaire du registre et du Store, icônes, tailles |
| `fastsweep/uninstall.py` | Désinstalleurs, repli UAC, suivi des processus, création des points de restauration |
| `fastsweep/cleanup.py` | Résidus du registre et des fichiers, sauvegardes, Corbeille |
| `fastsweep/restore_points.py` | Lecture et suppression des points de restauration, protection du plus récent |
| `fastsweep/processes.py`, `winproc.py` | Fenêtres et applications ouvertes, fermeture forcée ou douce, Explorateur (Win32 via ctypes) |
| `fastsweep/temp_files.py` | Fichiers temporaires : emplacements, garde-fous, analyse et nettoyage, Corbeille |
| `fastsweep/updater.py`, `update_ui.py` | Mise à jour depuis les releases GitHub : recherche, téléchargement vérifié, remplacement de l'exécutable ; fenêtre de mise à jour |
| `fastsweep/about.py` | Section « À propos » des Réglages |
| `fastsweep/settings_page.py` | Page Réglages |
| `fastsweep/palette.py` | Palette de recherche et son raccourci global |
| `fastsweep/window.py`, `open_apps_page.py`, `background_page.py`, `temp_page.py`, `restore_page.py`, `dialogs.py` | Interface |
| `fastsweep/widgets.py`, `theme.py`, `glyphs.py`, `backdrop.py` | Composants WinUI, thèmes, icônes, Acrylic |
| `fastsweep/i18n.py` | Textes français et anglais |
| `tests/` | Tests unitaires et d'interface |

### Licence

FastSweep est distribué sous [licence MIT](LICENSE).

---

<p align="center">Bulls64</p>
