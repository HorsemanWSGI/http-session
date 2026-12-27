## Changelog

### 0.8 (2026-12-27)

- Added the `autoload` option of `http_session.asgi.SessionMiddleware`. With
  `False`, the session is only read by `await session.load()`: a request that
  doesn't use it never reaches the store.
- `Session.persist` and `AsyncSession.persist` tell if the store was used, and so
  if the cookie has to be sent. A subclass that overrides them has to do it too.
- Added `SignedCookieManager.make_session`, `get_signed_id` and `read_id`, for the
  frameworks that have their own middleware.

### 0.7 (2026-12-27)

- Added `http_session.aio.AsyncSession`: a session with `await load()` and
  `await persist()`, for the frameworks that have their own middleware.
- **Breaking change**: the sessions of `http_session.asgi.SessionMiddleware` are
  of this class. Its `session_factory` argument replaces the one of the manager,
  which is only used by the WSGI middleware.

### 0.6 (2026-12-27)

- Added `http_session.asgi.SessionMiddleware`, for any ASGI application. It
  uses an `AsyncStore`, or any other store in threads.
- `SignedCookieManager` accepts an `AsyncStore`, for this middleware. The WSGI
  one refuses it, and so does a `Session` that would have to wait for it.
- `AsyncStore` can be imported from `http_session`.
- The documentation has examples for Bottle, Flask, Starlette and BlackSheep.

### 0.5 (2026-12-27)

- **Breaking change**: the cookie is now `HttpOnly` by default, in `cookie` and
  in `middleware`. If JavaScript has to read it, pass `httponly=False`.
- Added `Session.renew()`: it changes the sid of the session and keeps its
  data. The previous session is removed from the store when the new one is
  persisted.
- Added `Marshaller`, the protocol of what the stores use to write the data of
  the sessions: anything with `dumps` and `loads`, such as the modules `json`,
  `orjson` and `pickle`.
- Added `http_session.aio`, for the event loops: `AsyncStore` is the base of
  the stores that are async, and `ThreadedStore` runs any other in threads.

### 0.4 (2026-12-24)

- `SignedCookieManager` now logs a warning when it is created without
  expiration (`TTL` set to `0` or `None`).
- The documentation is now written in Markdown.

### 0.3 (2026-12-24)

- Dropped support for Python 3.10 and older. Python 3.11 or newer is required.
- small fixes : added time zone on expiration.

### 0.2 (2021-11-08)

- Invalid time signature now trigger the generation of a new cookie.

### 0.1 (2021-11-08)

- Fork-evolution from `cromlech.session`
