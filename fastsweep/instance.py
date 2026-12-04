"""Une seule instance de FastSweep par session : un second lancement réveille la première (fenêtre ou panneau du
mode mini) puis s'arrête.

A single FastSweep instance per session: a second launch wakes the first one (window or mini mode panel), then stops.

Les deux instances se parlent par un canal local nommé (tube nommé sous Windows), réservé à l'utilisateur courant
(UserAccessOption) : un autre compte ne peut ni s'y connecter ni réveiller FastSweep. Seuls trois messages existent.
The two instances talk over a named local channel (named pipe on Windows), restricted to the current user
(UserAccessOption): another account can neither connect nor wake FastSweep. Only three messages exist.
"""
from __future__ import annotations

import getpass
import os
import re

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .system import is_windows

# Mutex nommé tenu tant que FastSweep tourne : l'installateur (installer/FastSweep.iss) attend qu'il disparaisse.
# Named mutex held while FastSweep runs: the installer (installer/FastSweep.iss) waits for it to go away.
APP_MUTEX = "FastSweep-AppMutex"
_mutex_handles: list[int] = []

SHOW, MINI, CLOSE_ALL, ACK = b"show", b"mini", b"closeall", b"ok"  # l'accusé de réception évite de raccrocher avant la lecture / the ack avoids hanging up before the read
MAX_MESSAGE = 16  # octets lus au plus : rien d'autre n'est attendu / bytes read at most: nothing else is expected
TIMEOUT_MS = 1500


def hold_app_mutex() -> bool:
    """Annonce à l'installateur que FastSweep tourne (dans cette session et, si Windows l'accepte, dans les autres).

    Tells the installer FastSweep is running (in this session and, when Windows allows it, in the others).
    """
    if not is_windows() or _mutex_handles:
        return bool(_mutex_handles)
    try:
        from . import winproc

        for name in (APP_MUTEX, "Global\\" + APP_MUTEX):
            handle = winproc.create_mutex(name)
            if handle:
                _mutex_handles.append(handle)  # gardé jusqu'à la fin du processus / kept until the process ends
    except (AttributeError, OSError):
        pass
    return bool(_mutex_handles)


def server_name() -> str:
    """Nom du canal : un par utilisateur et par session (Bureau à distance, changement rapide d'utilisateur).

    Channel name: one per user and per session (Remote Desktop, fast user switching).
    """
    try:
        user = getpass.getuser()
    except (OSError, KeyError):
        user = os.environ.get("USERNAME", "user")
    session = "0"
    if is_windows():
        try:
            from . import winproc

            session = str(winproc.current_session())
        except (AttributeError, OSError):
            pass
    return "FastSweep-" + re.sub(r"[^A-Za-z0-9_.-]", "_", f"{user}-{session}")


class SingleInstance(QObject):
    """Côté première instance : écoute et émet ``activated`` ; côté seconde : ``notify_running``.

    First instance side: listens and emits ``activated``; second instance side: ``notify_running``.
    """

    activated = Signal(bool)  # True : le mode mini est demandé / True: mini mode is requested
    close_all_requested = Signal()  # raccourci « Tout fermer » / the "Close all" shortcut

    def __init__(self, name: str | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.name = name or server_name()
        self.server: QLocalServer | None = None
        self._buffers: dict[QLocalSocket, bytes] = {}

    def notify_running(self, mini: bool = False, close_all: bool = False) -> bool:
        """Réveille l'instance déjà lancée (ou lui demande de tout fermer) ; False s'il n'y en a pas.

        Wakes the instance already running (or asks it to close everything); False when there is none.
        Une connexion réussie prouve qu'elle tourne : ce lancement s'arrête même si elle tarde à lire le message,
        plutôt que d'ouvrir une seconde copie.
        A successful connection proves it runs: this launch stops even if it is slow to read the message, rather
        than opening a second copy.
        """
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(TIMEOUT_MS):
            return False
        if is_windows():
            # Le lancement qu'on vient de faire a le droit de passer au premier plan : on le cède à l'autre instance.
            # The launch just made may come to the front: that right is handed to the other instance.
            try:
                from . import winproc

                winproc.allow_set_foreground()
            except (AttributeError, OSError):
                pass
        socket.write(CLOSE_ALL if close_all else MINI if mini else SHOW)
        socket.waitForBytesWritten(TIMEOUT_MS)
        socket.waitForReadyRead(TIMEOUT_MS)  # « ok » : message lu, on peut raccrocher / "ok": message read, we may hang up
        socket.disconnectFromServer()
        if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            socket.waitForDisconnected(TIMEOUT_MS)  # laisse partir le message / lets the message go
        return True

    def listen(self) -> bool:
        """Devient l'instance principale. / Becomes the main instance."""
        if self.server is not None and self.server.isListening():
            return True
        server = self.server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # ce compte seulement / this account only
        server.newConnection.connect(self._accept)
        if not server.listen(self.name):
            QLocalServer.removeServer(self.name)  # reste d'une instance arrêtée brutalement / leftover of a killed instance
            if not server.listen(self.name):
                return False
        return True

    def release(self) -> None:
        """Libère le canal juste avant que FastSweep se relance lui-même (administrateur, mise à jour).

        Frees the channel right before FastSweep relaunches itself (administrator, update).
        """
        if self.server is not None:
            self.server.close()
        for socket in list(self._buffers):  # connexions en cours : coupées / pending connections: cut
            for signal, slot in ((socket.readyRead, self._ready_read), (socket.disconnected, self._disconnected)):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            socket.abort()
            socket.deleteLater()
        self._buffers.clear()

    def _accept(self) -> None:
        # Méthodes de cet objet, jamais des lambdas : Qt coupe ces liens quand l'objet disparaît, alors qu'un signal
        # émis pendant sa destruction appellerait une lambda sur un objet déjà libéré (plantage).
        # Methods of this object, never lambdas: Qt cuts these links when the object goes away, whereas a signal
        # emitted during its destruction would call a lambda on an object already freed (crash).
        while self.server is not None and (socket := self.server.nextPendingConnection()) is not None:
            self._buffers[socket] = b""
            socket.readyRead.connect(self._ready_read)
            socket.disconnected.connect(self._disconnected)
            if socket.bytesAvailable():
                self._read(socket)

    def _ready_read(self) -> None:
        socket = self.sender()
        if isinstance(socket, QLocalSocket):
            self._read(socket)

    def _disconnected(self) -> None:
        socket = self.sender()
        if isinstance(socket, QLocalSocket):
            self._finish(socket)

    def _read(self, socket: QLocalSocket) -> None:
        data = self._buffers.get(socket, b"") + bytes(socket.read(MAX_MESSAGE))
        self._buffers[socket] = data[:MAX_MESSAGE]
        if data in (SHOW, MINI, CLOSE_ALL):
            self._buffers.pop(socket, None)
            socket.write(ACK)
            socket.flush()
            socket.disconnectFromServer()  # après l'envoi de l'accusé / after the ack is sent
            if data == CLOSE_ALL:
                self.close_all_requested.emit()
            else:
                self.activated.emit(data == MINI)

    def _finish(self, socket: QLocalSocket) -> None:
        if socket in self._buffers:  # message incomplet : ignoré / incomplete message: ignored
            self._read(socket)
            self._buffers.pop(socket, None)
        socket.deleteLater()
