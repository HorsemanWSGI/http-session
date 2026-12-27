"""The stores, for what runs in an event loop.

A store that is async inherits from `AsyncStore`. The others can be used as
they are, in threads: see `ThreadedStore`.
"""
import asyncio
import typing as t
from contextvars import copy_context
from functools import partial
from .meta import AsyncStore, Store, SessionData
from .session import Session


__all__ = [
    'AsyncSession', 'AsyncStore', 'ThreadedStore', 'in_thread',
    'uninterrupted'
]


T = t.TypeVar('T')


async def uninterrupted(running: 'asyncio.Future[T]') -> T:
    """Wait for its end, even when the request is cancelled meanwhile.
    """
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await asyncio.wait((running,))
        raise


async def in_thread(func: t.Callable[..., T], /, *args: t.Any) -> T:
    """Call a function that blocks, and always wait for its end.
    A thread can't be interrupted. With `asyncio.to_thread`, a cancelled
    request would be over while its session is still being written.
    """
    return await uninterrupted(asyncio.get_running_loop().run_in_executor(
        None, partial(copy_context().run, func, *args)))


class ThreadedStore(AsyncStore):
    """Use a `Store`, that blocks, without blocking the event loop.
    It has to support being called from several threads.
    """

    def __init__(self, store: Store) -> None:
        self.store = store
        self.TTL = store.TTL

    async def get(self, sid: str) -> t.Optional[SessionData]:
        return await in_thread(self.store.get, sid)

    async def set(self, sid: str, session: SessionData) -> None:
        await in_thread(self.store.set, sid, session)

    async def delete(self, sid: str) -> None:
        await in_thread(self.store.delete, sid)

    async def clear(self, sid: str) -> None:
        await in_thread(self.store.clear, sid)

    async def touch(self, sid: str) -> None:
        await in_thread(self.store.touch, sid)

    async def flush_expired_sessions(self) -> None:
        await in_thread(self.store.flush_expired_sessions)


class AsyncSession(Session):
    """A session whose store is awaited: once by `load`, before anything else,
    and once by `persist`. In between, it is used as any other.
    """
    store: AsyncStore  # type: ignore[assignment]

    def __init__(self, sid: str, store: AsyncStore, new: bool = False) -> None:
        super().__init__(sid, store, new=new)  # type: ignore[arg-type]

    async def load(self) -> None:
        """Read the data, unless it already was.
        """
        if self._data is None:
            self._data = (
                {} if self.new else await self.store.get(self.sid) or {})

    @property
    def data(self) -> SessionData:
        if self._data is None:
            raise RuntimeError(
                'The session was not read: use `await session.load()` first.')
        return self._data

    async def persist(  # type: ignore[override]
            self, force: bool = False) -> bool:
        if force or self._modified:
            if self.previous_sid is None:
                await self._write()
            else:
                # If the request is cancelled between the two, the previous
                # session must not be left behind.
                await uninterrupted(asyncio.ensure_future(self._write()))
            return True
        if self.accessed and not self.new:
            # We are alive, please keep us that way.
            await self.store.touch(self.sid)
            return True
        return False

    async def _write(self) -> None:
        await self.load()  # `save` doesn't need the data to be read.
        await self.store.set(self.sid, self.data)
        self._modified = False
        if self.previous_sid is not None:
            if await self.store.get(self.previous_sid):
                await self.store.delete(self.previous_sid)
            self.previous_sid = None
