"""The stores, for what runs in an event loop.

A store that is async inherits from `AsyncStore`. The others can be used as
they are, in threads: see `ThreadedStore`.
"""
import asyncio
import typing as t
from abc import ABC, abstractmethod
from contextvars import copy_context
from functools import partial
from .meta import Store, SessionData


T = t.TypeVar('T')


async def in_thread(func: t.Callable[..., T], /, *args: t.Any) -> T:
    """Call a function that blocks, and always wait for its end.
    A thread can't be interrupted. With `asyncio.to_thread`, a cancelled
    request would be over while its session is still being written.
    """
    running = asyncio.get_running_loop().run_in_executor(
        None, partial(copy_context().run, func, *args))
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await asyncio.wait((running,))
        raise


class AsyncStore(ABC):
    """The methods of a `Store`, to be awaited.
    """
    TTL: t.Optional[int] = None

    async def touch(self, sid: str) -> None:
        """Extend the life of a session that was only read.
        """

    async def flush_expired_sessions(self) -> None:
        """Remove all the expired sessions.
        Implement if that makes sense in your store context.
        """
        raise NotImplementedError

    async def clear(self, sid: str) -> None:
        """Empty the session. By default, it is deleted.
        """
        await self.delete(sid)

    @abstractmethod
    async def get(self, sid: str) -> t.Optional[SessionData]:
        raise NotImplementedError

    @abstractmethod
    async def set(self, sid: str, session: SessionData) -> None:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, sid: str) -> None:
        raise NotImplementedError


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
