"""
The async counterpart of the stores.
"""
import asyncio
import threading
import pytest
from contextvars import ContextVar
from http_session.aio import AsyncSession, AsyncStore, ThreadedStore, in_thread
from http_session.meta import Store
from unittest.mock import AsyncMock, Mock


class MinimalStore(AsyncStore):

    def __init__(self):
        self.sessions = {}

    async def get(self, sid):
        return self.sessions.get(sid)

    async def set(self, sid, session):
        self.sessions[sid] = session

    async def delete(self, sid):
        self.sessions.pop(sid, None)


def test_async_store_interface():
    with pytest.raises(TypeError):
        AsyncStore()
    assert AsyncStore.__abstractmethods__ == {'delete', 'get', 'set'}

    # Whatever has a store has its async version.
    for name in ('clear', 'delete', 'flush_expired_sessions', 'get', 'set',
                 'touch'):
        assert hasattr(Store, name) and hasattr(AsyncStore, name)


def test_async_store_defaults():
    async def main():
        store = MinimalStore()
        assert store.TTL is None

        await store.set('a sid', {'name': 'John'})
        await store.touch('a sid')
        assert await store.get('a sid') == {'name': 'John'}

        await store.clear('a sid')
        assert await store.get('a sid') is None

        with pytest.raises(NotImplementedError):
            await store.flush_expired_sessions()

    asyncio.run(main())


def test_threaded_store(store):
    async def main():
        store.TTL = 300
        threaded = ThreadedStore(store)
        assert threaded.TTL == 300
        assert await threaded.get('a sid') is None

        await threaded.set('a sid', {'name': 'John'})
        assert list(store) == ['a sid']
        assert await threaded.get('a sid') == {'name': 'John'}

        await threaded.touch('a sid')
        store.touch.assert_called_once_with('a sid')

        await threaded.clear('a sid')
        assert await threaded.get('a sid') == {}

        await threaded.delete('a sid')
        assert list(store) == []

        # The errors are those of the store.
        with pytest.raises(KeyError):
            await threaded.delete('a sid')
        with pytest.raises(NotImplementedError):
            await threaded.flush_expired_sessions()

    asyncio.run(main())


def test_threaded_store_runs_out_of_the_loop():
    async def main():
        threads = []
        store = Mock(TTL=None)
        store.get.side_effect = lambda sid: threads.append(
            threading.get_ident())
        await ThreadedStore(store).get('a sid')
        assert threads and threads[0] != threading.get_ident()

    asyncio.run(main())


def test_in_thread_context():
    variable = ContextVar('variable')

    async def main():
        variable.set('from the loop')
        assert await in_thread(variable.get) == 'from the loop'

    asyncio.run(main())


def test_cancelled_while_writing():
    """The cancellation waits for the end of the thread.
    """
    log, started, finish = [], threading.Event(), threading.Event()

    def write(sid, session):
        started.set()
        finish.wait(5)
        log.append('written')

    async def main():
        store = ThreadedStore(Mock(TTL=None, set=write))
        task = asyncio.create_task(store.set('a sid', {}))
        await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0.05)
        assert not task.done()

        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        log.append('cancelled')

    asyncio.run(main())
    assert log == ['written', 'cancelled']


def test_async_session():
    async def main():
        store = MinimalStore()
        await store.set('a sid', {'name': 'John'})
        session = AsyncSession('a sid', store)
        with pytest.raises(RuntimeError, match='load'):
            session['name']
        with pytest.raises(RuntimeError, match='load'):
            session.renew()
        assert (session.sid, session.modified) == ('a sid', False)

        await session.load()
        session['name'] = 'Jane'
        await session.load()  # The changes are not lost.
        await session.persist()
        assert store.sessions == {'a sid': {'name': 'Jane'}}
        assert session.modified is False

    asyncio.run(main())


def test_async_session_save_without_reading():
    async def main():
        store = MinimalStore()
        session = AsyncSession('a sid', store, new=True)
        session.save()
        await session.persist()
        assert store.sessions == {'a sid': {}}

    asyncio.run(main())


def test_async_session_touch():
    """Only what was read, and was already in the store.
    """
    async def main():
        store = MinimalStore()
        store.touch = AsyncMock()
        assert await AsyncSession('unread', store).persist() is False
        new = AsyncSession('new', store, new=True)
        await new.load()
        assert await new.persist() is False
        store.touch.assert_not_called()

        session = AsyncSession('a sid', store)
        await session.load()
        assert await session.persist() is True
        store.touch.assert_awaited_once_with('a sid')
        assert store.sessions == {}

        assert await session.persist(force=True) is True
        assert store.sessions == {'a sid': {}}

    asyncio.run(main())
