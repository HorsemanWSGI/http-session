"""The stores, for what runs in an event loop.

A store that is async inherits from `AsyncStore`. The others can be used as
they are, in threads: see `ThreadedStore`.
"""
import asyncio
import typing as t
from contextvars import copy_context
from functools import partial
from .meta import AsyncStore, Store, SessionData


__all__ = ['AsyncStore', 'ThreadedStore', 'in_thread', 'uninterrupted']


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
