"""
The middleware is called as an ASGI server does, without any framework.
"""
import asyncio
import threading
import pytest
from http_session import AsyncStore, Session, SignedCookieManager
from http_session.asgi import SessionMiddleware
from http_session.aio import AsyncSession, ThreadedStore
from unittest.mock import AsyncMock


class AsyncMemoryStore(AsyncStore):

    def __init__(self, **sessions):
        self.sessions = sessions
        self.touched = []

    async def get(self, sid):
        await asyncio.sleep(0)
        return dict(self.sessions.get(sid, {}))

    async def set(self, sid, session):
        await asyncio.sleep(0)
        self.sessions[sid] = dict(session)

    async def delete(self, sid):
        await asyncio.sleep(0)
        del self.sessions[sid]

    async def touch(self, sid):
        self.touched.append(sid)


def make_manager(store):
    return SignedCookieManager(store, secret='mysecret', salt='pepper')


def view(change):
    """An application that does something with the session.
    """
    async def app(scope, receive, send):
        body = repr(change(scope['httpsession'])).encode()
        await send({'type': 'http.response.start', 'status': 200,
                    'headers': [(b'content-type', b'text/plain')]})
        await send({'type': 'http.response.body', 'body': body})
    return app


async def call(app, *cookies, **scope):
    """Returns the body, and the cookie if there is one.
    """
    sent = []

    async def send(message):
        sent.append(message)

    await app({
        'type': 'http', 'headers': [(b'cookie', c.encode()) for c in cookies],
        **scope
    }, None, send)
    start, body = sent
    assert start['headers'][0] == (b'content-type', b'text/plain')
    found = [v.decode() for k, v in start['headers'] if k == b'set-cookie']
    assert len(found) < 2
    return body['body'].decode(), found[0] if found else None


def count(session):
    session['n'] = session.get('n', 0) + 1
    return session['n']


def test_counter():
    async def main():
        store = AsyncMemoryStore()
        manager = make_manager(store)
        app = SessionMiddleware(view(count), manager)
        body, cookie = await call(app)
        sid = manager.get_id(cookie)
        assert body == '1' and store.sessions == {sid: {'n': 1}}

        body, cookie = await call(app, cookie)
        assert body == '2' and store.sessions == {sid: {'n': 2}}
        assert manager.get_id(cookie) == sid

        # Another client has its own session
        assert (await call(app))[0] == '1'

    asyncio.run(main())


def test_new_session_unmodified():
    async def main():
        store = AsyncMemoryStore()
        app = SessionMiddleware(
            view(lambda session: session.get('n')), make_manager(store))
        assert await call(app) == ('None', None)
        assert store.sessions == {} and store.touched == []

    asyncio.run(main())


def test_read_session():
    """It is kept alive, and its cookie too.
    """
    async def main():
        store = AsyncMemoryStore(known={'n': 1})
        manager = make_manager(store)
        app = SessionMiddleware(
            view(lambda session: session['n']), manager)
        body, cookie = await call(app, manager.cookie('known'))
        assert body == '1' and manager.get_id(cookie) == 'known'
        assert store.touched == ['known']

    asyncio.run(main())


def test_renew():
    async def main():
        store = AsyncMemoryStore(known={'n': 1})
        manager = make_manager(store)
        app = SessionMiddleware(view(Session.renew), manager)
        previous = manager.cookie('known')
        _, cookie = await call(app, previous)
        sid = manager.get_id(cookie)
        assert sid != 'known'
        assert store.sessions == {sid: {'n': 1}}

        # A new session has nothing to delete, and this store would fail.
        await call(app)
        assert len(store.sessions) == 2

    asyncio.run(main())


def test_forged_cookie():
    async def main():
        store = AsyncMemoryStore(known={'n': 1})
        forger = SignedCookieManager(store, secret='guess', salt='pepper')
        app = SessionMiddleware(view(dict), make_manager(store))
        assert await call(app, forger.cookie('known')) == ('{}', None)

    asyncio.run(main())


def test_several_cookie_headers():
    async def main():
        manager = make_manager(AsyncMemoryStore(known={'n': 1}))
        app = SessionMiddleware(view(dict), manager)
        signed = f"sid={manager.sign_id('known')}"
        body, _ = await call(app, 'a=1', signed, 'b=2')
        assert body == "{'n': 1}"

    asyncio.run(main())


def test_cookie_options():
    async def main():
        manager = make_manager(AsyncMemoryStore())

        async def attributes(*, root_path='', **options):
            app = SessionMiddleware(view(count), manager, **options)
            _, cookie = await call(app, root_path=root_path)
            return cookie.split('; ')[2:]

        # Without a domain, it is only for the host that gave it.
        assert await attributes() == [
            'Path=/', 'Secure', 'HttpOnly', 'SameSite=Lax']
        assert await attributes(
            root_path='/app', secure=False, httponly=False,
            samesite='Strict', domain='example.com'
        ) == ['Domain=example.com', 'Path=/app', 'SameSite=Strict']

    asyncio.run(main())


def test_load_on_demand():
    """A request that doesn't use its session never reaches the store.
    """
    async def app(scope, receive, send):
        session = scope['httpsession']
        if scope['path'] != '/unused':
            await session.load()
            if scope['path'] == '/write':
                session['n'] += 1
        await view(lambda session: session.accessed)(scope, receive, send)

    async def main():
        store = AsyncMemoryStore(known={'n': 1})
        store.get = AsyncMock(side_effect=store.get)
        manager = make_manager(store)
        app_ = SessionMiddleware(app, manager, autoload=False)
        cookie = manager.cookie('known')

        assert await call(app_, cookie, path='/unused') == ('False', None)
        store.get.assert_not_called()
        assert store.touched == []

        body, extended = await call(app_, cookie, path='/read')
        assert body == 'True' and manager.get_id(extended) == 'known'
        assert store.touched == ['known']

        _, extended = await call(app_, cookie, path='/write')
        assert manager.get_id(extended) == 'known'
        assert store.sessions == {'known': {'n': 2}}

    asyncio.run(main())


def test_session_factory():
    class CountingSession(AsyncSession):

        def count(self):
            return count(self)

    async def main():
        app = SessionMiddleware(
            view(lambda session: session.count()),
            make_manager(AsyncMemoryStore()),
            session_factory=CountingSession)
        assert (await call(app))[0] == '1'

    asyncio.run(main())


def test_scope():
    """The one of the server is not changed, and the key can be chosen.
    """
    seen = []

    async def app(scope, receive, send):
        seen.append(scope)

    async def main():
        middleware = SessionMiddleware(
            app, make_manager(AsyncMemoryStore()), scope_key='session')
        given = {'type': 'http', 'headers': []}
        await middleware(given, None, None)
        assert given == {'type': 'http', 'headers': []}
        assert isinstance(seen[0]['session'], Session)

        # What is neither a request nor a WebSocket is left untouched.
        lifespan = {'type': 'lifespan'}
        await middleware(lifespan, None, None)
        assert seen[1] is lifespan

    asyncio.run(main())


def test_websocket():
    """The session can be read. It is not saved.
    """
    async def main():
        store = AsyncMemoryStore(known={'n': 1})
        manager = make_manager(store)
        sent = []

        async def app(scope, receive, send):
            sent.append(scope['httpsession']['n'])
            scope['httpsession']['n'] = 2
            await send({'type': 'websocket.accept'})

        async def send(message):
            sent.append(message)

        cookie = manager.cookie('known').encode()
        await SessionMiddleware(app, manager)(
            {'type': 'websocket', 'headers': [(b'cookie', cookie)]},
            None, send)
        assert sent == [1, {'type': 'websocket.accept'}]
        assert store.sessions == {'known': {'n': 1}}

    asyncio.run(main())


def test_sync_store(store):
    """It is only used in threads.
    """
    threads = set()
    for name in ('get', 'set'):
        def spy(*args, method=getattr(store, name)):
            threads.add(threading.get_ident())
            return method(*args)
        setattr(store, name, spy)

    async def main():
        app = SessionMiddleware(view(count), make_manager(store))
        assert isinstance(app.store, ThreadedStore)
        _, cookie = await call(app)
        assert (await call(app, cookie))[0] == '2'
        assert threads and threading.get_ident() not in threads

    asyncio.run(main())


def test_cancelled_while_saving():
    """The previous session of a renewed one is always deleted.
    """
    async def main():
        saving = asyncio.Event()

        class SlowStore(AsyncMemoryStore):

            async def set(self, sid, session):
                await super().set(sid, session)
                saving.set()
                await asyncio.sleep(0.05)

        store = SlowStore(known={'user': 'john'})
        manager = make_manager(store)

        def logout(session):
            session.clear()
            session.renew()

        app = SessionMiddleware(view(logout), manager)
        task = asyncio.create_task(call(app, manager.cookie('known')))
        await saving.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert list(store.sessions.values()) == [{}]

    asyncio.run(main())


def test_async_store_used_as_a_sync_one():
    """It fails, instead of silently losing the session.
    """
    store = AsyncMemoryStore()
    with pytest.raises(TypeError, match='async'):
        Session('a sid', store).data
    session = Session('a sid', store, new=True)
    session['n'] = 1
    with pytest.raises(TypeError, match='async'):
        session.persist()
    assert session.modified is True
    with pytest.raises(TypeError, match='WSGI'):
        make_manager(store).middleware(None)
