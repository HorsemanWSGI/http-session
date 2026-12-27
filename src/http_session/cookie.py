import uuid
import logging
import secrets
import typing as t
import hashlib
import itsdangerous
from enum import Enum
from biscuits import parse, Cookie  # type: ignore[import-not-found]
from datetime import datetime, timedelta, timezone
from functools import wraps
from .meta import AsyncStore, Store
from .session import Session, SessionFactory


logger = logging.getLogger(__name__)


Environ = t.Dict[str, t.Any]
StartResponse = t.Callable[..., t.Callable[[bytes], t.Any]]
S = t.TypeVar('S', bound=Session)


WSGIApp = t.Callable[[Environ, StartResponse], t.Iterable[bytes]]


HashAlgorithm = Enum(  # type: ignore[misc]
    'Algorithm', {
        name: getattr(hashlib, name)
        for name in hashlib.algorithms_guaranteed
    }
)


class SameSite(Enum):
    lax = 'Lax'
    strict = 'Strict'
    none = 'None'


class SignedCookieManager:

    def __init__(self,
                 store: t.Union[Store, AsyncStore],
                 secret: str,
                 salt: t.Optional[str] = None,
                 digest: str = HashAlgorithm.sha1.name,  # type: ignore[attr-defined]
                 TTL: t.Optional[int] = 300,  # lifespan in seconds.
                 cookie_name: str = 'sid',
                 session_factory: SessionFactory = Session) -> None:
        if not TTL:
            logger.warning(
                '%s created with TTL=%r: the signature of the cookies will '
                'never expire. A stolen cookie stays valid as long as its '
                'session exists in the store.', type(self).__name__, TTL)
        self.store = store
        self.TTL = TTL
        self.cookie_name = cookie_name
        self.session_factory = session_factory
        if salt is None:
            salt = secrets.token_hex(8)
        self._signer = itsdangerous.TimestampSigner(
            secret, salt=salt,
            digest_method=HashAlgorithm[digest].value
        )

    def generate_id(self) -> str:
        return str(uuid.uuid4())

    def sign_id(self, sid: str) -> str:
        return str(self._signer.sign(sid), 'utf-8')

    def verify_id(self, sid: str) -> bytes:
        if self.TTL:
            return self._signer.unsign(sid, max_age=self.TTL)
        return self._signer.unsign(sid)

    def make_session(self,
                     signed_sid: t.Optional[str],
                     factory: t.Callable[..., S],
                     store: t.Union[Store, AsyncStore]) -> S:
        """The session of a cookie, given its value, or a new one if there is
        none or if it is not valid. The store is not read yet.
        """
        sid = self.read_id(signed_sid) if signed_sid else None
        if sid is None:
            return factory(self.generate_id(), store, new=True)
        return factory(sid, store, new=False)

    def get_session(self, cookie: t.Optional[str] = None) -> Session:
        return self.make_session(
            self.get_signed_id(cookie), self.session_factory, self.store)

    def read_id(self, signed_sid: str) -> t.Optional[str]:
        """The sid, unless its signature is not valid.
        """
        try:
            return str(self.verify_id(signed_sid), 'utf-8')
        except itsdangerous.exc.BadSignature:
            # Expired, malformed or tampered.
            return None

    def get_signed_id(self, cookie: t.Optional[str]) -> t.Optional[str]:
        """The value of our cookie, in the header.
        """
        signed_sid: t.Optional[str] = (
            parse(cookie).get(self.cookie_name) if cookie else None)
        return signed_sid

    def get_id(self, cookie: str) -> t.Optional[str]:
        signed_sid = self.get_signed_id(cookie)
        return self.read_id(signed_sid) if signed_sid else None

    def cookie(self,
               sid: str,
               path: str = "/",
               domain: t.Optional[str] = "localhost",
               secure: bool = True,
               samesite: t.Union[SameSite, str] = SameSite.lax,
               httponly: bool = True) -> str:
        """We enforce the expiration.
        """
        samesite = SameSite(samesite)
        if samesite is SameSite.none and not secure:
            raise ValueError('SameSite `None` requires a secure context.')

        if self.TTL:
            # Generate the expiration date using the TTL
            expires = datetime.now(timezone.utc) + timedelta(
                seconds=self.TTL)
        else:
            expires = None

        # Create the cookie containing the ssid.
        cookie = Cookie(
            name=self.cookie_name,
            value=self.sign_id(sid),
            path=path,
            domain=domain,
            secure=secure,
            expires=expires,
            samesite=samesite.value,
            httponly=httponly,
        )

        value = str(cookie)

        # Check value
        if len(value) > 4093:  # 4096 - 3 bytes of overhead
            raise ValueError('The Cookie is over 4093 bytes.')

        return value

    def middleware(self, app: WSGIApp,
                   environ_key: str = 'httpsession',
                   secure: bool = True,
                   samesite: t.Union[SameSite, str] = SameSite.lax,
                   httponly: bool = True) -> WSGIApp:
        if isinstance(self.store, AsyncStore):
            raise TypeError(
                'A WSGI application needs a `Store`, not an `AsyncStore`.')

        @wraps(app)
        def session_wrapper(
                environ: Environ,
                start_response: StartResponse) -> t.Iterable[bytes]:

            def session_start_response(
                    status: str,
                    headers: t.List[t.Tuple[str, str]],
                    exc_info: t.Any = None) -> t.Callable[[bytes], t.Any]:
                # Write down the session
                # This relies on the good use of the `save` method.
                session: Session = environ[environ_key]
                if session.modified or not session.new:
                    session.persist()
                    # Prepare the cookie
                    path = environ['SCRIPT_NAME'] or '/'
                    host = environ['HTTP_HOST']
                    if host.startswith('['):
                        # IPv6 address : no subdomain is possible. Without a
                        # domain, the cookie is bound to the exact host.
                        domain = None
                    else:
                        domain = host.split(':', 1)[0]
                    cookie = self.cookie(
                        session.sid,
                        path,
                        domain,
                        secure=secure,
                        samesite=samesite,
                        httponly=httponly
                    )

                    # Write the cookie header
                    headers.append(('Set-Cookie', cookie))

                # Return normally
                return start_response(status, headers, exc_info)

            session = self.get_session(environ.get('HTTP_COOKIE'))
            environ[environ_key] = session
            return app(environ, session_start_response)

        return session_wrapper
