"""The sessions of an ASGI application, whatever its framework.
"""
import asyncio
import typing as t
from .aio import ThreadedStore, uninterrupted
from .cookie import SameSite, SignedCookieManager
from .meta import AsyncStore
from .session import Session


Scope = t.MutableMapping[str, t.Any]
Message = t.MutableMapping[str, t.Any]
Receive = t.Callable[[], t.Awaitable[Message]]
Send = t.Callable[[Message], t.Awaitable[None]]
ASGIApp = t.Callable[[Scope, Receive, Send], t.Awaitable[None]]


class SessionMiddleware:
    """Give a session to each request, in its scope.

    The store of the manager is an `AsyncStore`, or a `Store` that is then
    used in threads.

    The session is read before the application is called, so that its data can
    be used without waiting. It is saved when the response starts.

    The session of a WebSocket is read too, but it is never saved: there is no
    response to do it, nor to send a cookie.
    """

    def __init__(self,
                 app: ASGIApp,
                 manager: SignedCookieManager,
                 scope_key: str = 'httpsession',
                 secure: bool = True,
                 samesite: t.Union[SameSite, str] = SameSite.lax,
                 httponly: bool = True,
                 domain: t.Optional[str] = None) -> None:
        self.app = app
        self.manager = manager
        self.store: AsyncStore = (
            manager.store if isinstance(manager.store, AsyncStore)
            else ThreadedStore(manager.store))
        self.scope_key = scope_key
        self.secure = secure
        self.samesite = samesite
        self.httponly = httponly
        self.domain = domain  # None: only the host that gave the cookie.

    async def load(self, scope: Scope) -> Session:
        # HTTP/2 allows several headers.
        cookies = [value.decode('latin-1') for name, value in scope['headers']
                   if name == b'cookie']
        session = self.manager.get_session('; '.join(cookies) or None)
        if not session.new:
            session._data = await self.store.get(session.sid) or {}
        return session

    async def persist(self, session: Session) -> None:
        """What `Session.persist` does, for a store that is awaited.
        """
        if session.modified:
            await self.store.set(session.sid, session.data)
            previous = session.previous_sid
            if previous is not None and await self.store.get(previous):
                await self.store.delete(previous)
            session.previous_sid = None
            session._modified = False
        else:
            await self.store.touch(session.sid)

    def get_cookie(self, scope: Scope, session: Session) -> str:
        return self.manager.cookie(
            session.sid,
            scope.get('root_path') or '/',
            self.domain,
            secure=self.secure,
            samesite=self.samesite,
            httponly=self.httponly
        )

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] not in ('http', 'websocket'):
            return await self.app(scope, receive, send)

        session = await self.load(scope)
        scope = {**scope, self.scope_key: session}
        if scope['type'] == 'websocket':
            return await self.app(scope, receive, send)

        async def session_send(message: Message) -> None:
            if message['type'] == 'http.response.start' and (
                    session.modified or not session.new):
                # If the request is cancelled meanwhile, a renewed session
                # must not leave the previous one behind.
                await uninterrupted(
                    asyncio.ensure_future(self.persist(session)))
                cookie = self.get_cookie(scope, session)
                message = {**message, 'headers': [
                    *message.get('headers', ()),
                    (b'set-cookie', cookie.encode('latin-1'))
                ]}
            await send(message)

        await self.app(scope, receive, session_send)
