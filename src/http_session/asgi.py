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
    be used without waiting. Without `autoload`, `await session.load()` does it
    where it is needed: a request that doesn't use its session costs nothing.

    It is saved when the response starts.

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
                 session_factory: t.Callable[..., AsyncSession] = AsyncSession,
                 autoload: bool = True) -> None:
        self.app = app
        self.manager = manager
        self.store: AsyncStore = (
            manager.store if isinstance(manager.store, AsyncStore)
            else ThreadedStore(manager.store))
        self.session_factory = session_factory
        self.autoload = autoload
        self.scope_key = scope_key
        self.secure = secure
        self.samesite = samesite
        self.httponly = httponly
        self.domain = domain  # None: only the host that gave the cookie.

    def get_session(self, scope: Scope) -> AsyncSession:
        # HTTP/2 allows several headers.
        cookies = [value.decode('latin-1') for name, value in scope['headers']
                   if name == b'cookie']
        return self.manager.make_session(
            self.manager.get_signed_id('; '.join(cookies)),
            self.session_factory, self.store)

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

        session = self.get_session(scope)
        if self.autoload:
            await session.load()
        scope = {**scope, self.scope_key: session}
        if scope['type'] == 'websocket':
            return await self.app(scope, receive, send)

        async def session_send(message: Message) -> None:
            if (message['type'] == 'http.response.start'
                    and await session.persist()):
                cookie = self.get_cookie(scope, session)
                message = {**message, 'headers': [
                    *message.get('headers', ()),
                    (b'set-cookie', cookie.encode('latin-1'))
                ]}
            await send(message)

        await self.app(scope, receive, session_send)
