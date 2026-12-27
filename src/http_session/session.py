import uuid
import typing as t
from .meta import AsyncStore, Store, SessionData


class Session(t.Mapping[str, t.Any]):
    """ HTTP session implementation.
    This is an abstraction on top of a simple dict.
    It has flags to track modifications and access.
    Persistence should be handled and called exclusively
    in and through this abstraction.
    """
    _data: t.Optional[SessionData] = None  # Lazy loading

    # The sid before `renew`, until its data is removed from the store.
    previous_sid: t.Optional[str] = None

    def __init__(self, sid: str,
                 store: t.Union[Store, AsyncStore],
                 new: bool = False) -> None:
        self.sid = sid
        self.store = store
        self.new = new  # boolean : this is a new session.
        self._modified = False

    def __getitem__(self, key: str) -> t.Any:
        return self.data[key]

    def __setitem__(self, key: str, value: t.Any) -> None:
        self.data[key] = value
        self._modified = True

    def __delitem__(self, key: str) -> None:
        self.data.__delitem__(key)
        self._modified = True

    def __repr__(self) -> str:
        return self.data.__repr__()

    def __len__(self) -> int:
        return len(self.data)

    def __iter__(self) -> t.Iterator[str]:
        return iter(self.data)

    def __contains__(self, key: object) -> bool:
        return key in self.data

    def has_key(self, key: str) -> bool:
        return key in self.data

    def get(self, key: str, default: t.Any = None) -> t.Any:
        return self.data.get(key, default)

    @property
    def _sync_store(self) -> Store:
        if isinstance(self.store, AsyncStore):
            # Otherwise, it would silently be neither read nor written.
            raise TypeError(
                f'{type(self.store).__name__} is async: the session is read '
                'and persisted by `http_session.asgi.SessionMiddleware`.')
        return self.store

    @property
    def data(self) -> SessionData:
        if self._data is None:
            if self.new:
                self._data = {}
            else:
                # an empty data is returned if it's expired.
                self._data = self._sync_store.get(self.sid) or {}
        return self._data

    @property
    def accessed(self) -> bool:
        return self._data is not None

    @property
    def modified(self) -> bool:
        return self._modified

    def save(self) -> None:
        """Mark as dirty to allow persistence.
        This is dramatically important to use that method to mark
        the session to be written. If this method is not called,
        only new sessions or forced persistence will be taken into
        consideration.
        """
        self._modified = True

    def renew(self) -> None:
        """Change the sid and keep the data.
        To be used when the rights attached to the session change: whoever
        knew the previous sid can't use it to follow the session.
        The previous session is removed from the store by `persist`.
        """
        self.data  # Lazy loading: to be read before the sid changes.
        if self.previous_sid is None:
            # Renewed twice, only the first sid can be in the store.
            self.previous_sid = self.sid
        self.sid = str(uuid.uuid4())
        self._modified = True

    def persist(self, force: bool = False) -> bool:
        """Write the session if it was modified, or only extend its life if
        it was read. Tells if one or the other was done: if so, the life of
        the cookie has to be extended too.
        """
        if force or (not force and self._modified):
            store = self._sync_store
            store.set(self.sid, self.data)
            self._modified = False
            if self.previous_sid is not None:
                # Only now: if `set` fails, the previous session still exists.
                # Some stores fail to delete what they don't have, and `get`
                # gives either `None` or an empty mapping for it.
                if store.get(self.previous_sid):
                    store.delete(self.previous_sid)
                self.previous_sid = None
            return True
        if self.accessed and not self.new:
            # We are alive, please keep us that way.
            self._sync_store.touch(self.sid)
            return True
        return False

    def clear(self) -> None:
        self.data.clear()
        self._modified = True


# Called as `factory(sid, store, new=...)`.
SessionFactory = t.Callable[..., Session]
