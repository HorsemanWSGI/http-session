"""The sessions of an ASGI application, whatever its framework.
"""
import typing as t
from .aio import AsyncSession, ThreadedStore
from .cookie import SameSite, SignedCookieManager
from .meta import AsyncStore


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
                 domain: t.Optional[str] = None,
                 session_factory: t.Callable[..., AsyncSession] = AsyncSession
                 ) -> None:
        self.app = app
        self.manager = manager
        self.store: AsyncStore = (
            manager.store if isinstance(manager.store, AsyncStore)
            else ThreadedStore(manager.store))
        self.session_factory = session_factory
        self.scope_key = scope_key
        self.secure = secure
        self.samesite = samesite
        self.httponly = httponly
        self.domain = domain  # None: only the host that gave the cookie.

    async def get_session(self, scope: Scope) -> AsyncSession:
        # HTTP/2 allows several headers.
        cookies = [value.decode('latin-1') for name, value in scope['headers']
                   if name == b'cookie']
        sid = self.manager.get_id('; '.join(cookies)) if cookies else None
        new = sid is None
        session = self.session_factory(
            sid or self.manager.generate_id(), self.store, new=new)
        await session.load()
        return session

    def get_cookie(self, scope: Scope, session: AsyncSession) -> str:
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

        session = await self.get_session(scope)
        scope = {**scope, self.scope_key: session}
        if scope['type'] == 'websocket':
            return await self.app(scope, receive, send)

        async def session_send(message: Message) -> None:
            if message['type'] == 'http.response.start' and (
                    session.modified or not session.new):
                await session.persist()
                cookie = self.get_cookie(scope, session)
                message = {**message, 'headers': [
                    *message.get('headers', ()),
                    (b'set-cookie', cookie.encode('latin-1'))
                ]}
            await send(message)

        await self.app(scope, receive, session_send)
