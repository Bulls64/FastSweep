# FastSweep Mini — prototype (maquette D)

Prototype **autonome** du mode mini : un programme à part, lancé seul, qui ne modifie rien dans l'application de base. Il réutilise seulement ses briques (lecture des applications, fermeture, désinstallation, historique, thème) et lit sa langue et son thème.

## Lancer

- Double-cliquer sur `Lancer_FastSweep_Mini.bat`, ou
- depuis la racine du dépôt : `python prototypes\mini\fastsweep_mini.py`

Mêmes dépendances que FastSweep (`pip install -r requirements.txt`).

## Ce qu'il fait

- Au lancement, le panneau s'ouvre en bas à droite, au-dessus de l'horloge. Cliquer ailleurs le masque ; l'icône dans la zone de notification le rouvre (elle peut être rangée derrière la flèche ^). Clic droit sur l'icône → Quitter.
- Les 5 applications ouvertes qui utilisent le plus de mémoire, relues toutes les 5 s : ✕ les ferme aussitôt (fermeture forcée, comme FastSweep par défaut). « Tout fermer » demande confirmation.
- Tuiles : redémarrer l'Explorateur (avec confirmation), créer un point de restauration (droits administrateur nécessaires), historique de FastSweep.
- « Désinstaller rapidement… » : la liste devient celle des applications installées ; la corbeille ou Entrée lance le désinstalleur (après confirmation).
- ⚙ : rester affiché (ne plus se masquer), thème, langue, quitter. « Ouvrir FastSweep » lance l'application de base.
- Les actions sont notées dans l'historique de FastSweep.

## Tests

`python -m unittest prototypes/mini/test_mini.py` (sous Windows).

---

# FastSweep Mini — prototype (mockup D)

**Standalone** prototype of the mini mode: a separate program, run on its own, that changes nothing in the main application. It only reuses its building blocks (reading applications, closing, uninstalling, history, theme) and reads its language and theme.

Run `Lancer_FastSweep_Mini.bat` or `python prototypes\mini\fastsweep_mini.py` from the repository root. The panel opens bottom right above the clock; clicking elsewhere hides it and the notification-area icon brings it back (right-click → Quit). It lists the 5 open applications using the most memory (✕ closes instantly, "Close all" asks first), offers Explorer / Restore point / History tiles, and its search uninstalls installed applications directly.
