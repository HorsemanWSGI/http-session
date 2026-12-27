# http-session

`http_session` is the foundation of a session management system.
The provided prototypes allow implementations using a wide array of
backends.

`http_session` relies on three components:

The "store" prototyped in `http_session.meta.Store`
represents a store handling sessions. This store knows how to
retrieve, persist, clear or create sessions, using their SID.

The "session" implemented in `http_session.session.Session` represents
the session itself. It is discriminated by its sid and is able to set
and get key/value pairs and track the modifications and accesses.

The "manager" oversees the store and session, in order to interface
them with the browser. It is mainly used as a SID policy and middleware.
A functional implementation using secure cookies is provided in
`http_session.cookie.SignedCookieManager`.

## Installation

```console
$ pip install http_session
```

## Quick start

No storage backend is shipped with the package: the application provides
its own by subclassing `Store`. This one keeps the sessions in memory and
is only suitable for development:

```python
from copy import deepcopy
from http_session import SignedCookieManager, Store


class MemoryStore(Store):

    def __init__(self):
        self._sessions = {}

    def get(self, sid):
        return deepcopy(self._sessions.get(sid))

    def set(self, sid, session):
        self._sessions[sid] = deepcopy(session)

    def clear(self, sid):
        if sid in self._sessions:
            self._sessions[sid] = {}

    def delete(self, sid):
        self._sessions.pop(sid, None)


def app(environ, start_response):
    session = environ['httpsession']
    session['visits'] = session.get('visits', 0) + 1
    start_response('200 OK', [('Content-Type', 'text/plain')])
    return [f"Visits: {session['visits']}".encode()]


manager = SignedCookieManager(
    MemoryStore(), secret='change me', salt='change me too')
application = manager.middleware(app)
```

`application` is a regular WSGI application. The cookie is `Secure` by
default: to test over plain HTTP, pass `secure=False` to `middleware`.

## Using the session

The session reads and writes like a dict (`session[key]`, `get`, `in`,
`del`, `clear`), but has no `update`, `pop` or `setdefault`. Its data
is loaded from the store on first access.

- **Change the session before calling** `start_response`. That is when it is
  persisted; later changes are lost.

- **Call** `session.save()` **after changing a nested value.** Only direct
  assignments and deletions are detected:

  ```python
  session['cart'].append('book')
  session.save()
  ```

- A new session that is not modified is not stored and sets no cookie.

- **Call** `session.renew()` **when the rights of the user change**, typically
  at login and logout. The session gets a new sid and keeps its data, and the
  previous sid can't be used anymore. This prevents session fixation:

  ```python
  session['user'] = 'john'
  session.renew()
  ```

  The previous session is removed from the store when the new one is
  persisted. Code that writes to the store without `session.persist()` has
  to delete `session.previous_sid` itself.

## With a framework

The middleware of the manager wraps any WSGI application, and there is one for
[ASGI](#with-an-asgi-framework). The examples below keep the sessions in files,
with `pip install http_session_file`. They are complete: only the check of the
password is left out.

`secure=False` is for a local test over plain HTTP. Remove it in production,
where the site is served over HTTPS. The cookie is `HttpOnly` by default.

### With Bottle

Bottle has no sessions of its own. Its `request.environ` gives the one of the
middleware:

```python
from pathlib import Path
from bottle import Bottle, redirect, request, run
from http_session import SignedCookieManager
from http_session_file import FileStore

app = Bottle()


@app.get('/')
def index():
    user = request.environ['httpsession'].get('user')
    return {'user': user}


@app.post('/login')
def login():
    # Check the password here.
    session = request.environ['httpsession']
    session['user'] = request.forms.getunicode('user')
    session.renew()
    redirect('/')


@app.post('/logout')
def logout():
    session = request.environ['httpsession']
    session.clear()
    session.renew()
    redirect('/')


manager = SignedCookieManager(
    FileStore(Path('sessions'), 3600), TTL=3600,
    secret='change me', salt='change me too')
application = manager.middleware(app, secure=False)

if __name__ == '__main__':
    run(application, host='localhost', port=8080)
```

Give `application` to the server, and not `app`: without the middleware, there
is no session.

### With Flask

Replace `app.wsgi_app`, so that `app` is still the application to serve, and
`flask run` and the test client work as usual:

```python
from pathlib import Path
from flask import Flask, redirect, request
from http_session import SignedCookieManager
from http_session_file import FileStore

app = Flask(__name__)
manager = SignedCookieManager(
    FileStore(Path('sessions'), 3600), TTL=3600,
    secret='change me', salt='change me too')
app.wsgi_app = manager.middleware(app.wsgi_app, secure=False)


@app.get('/')
def index():
    user = request.environ['httpsession'].get('user')
    return {'user': user}


@app.post('/login')
def login():
    # Check the password here.
    session = request.environ['httpsession']
    session['user'] = request.form['user']
    session.renew()
    return redirect('/')


@app.post('/logout')
def logout():
    session = request.environ['httpsession']
    session.clear()
    session.renew()
    return redirect('/')


if __name__ == '__main__':
    app.run(host='localhost', port=8080)
```

`flask.session` is another session, and is not replaced. It keeps its data in
its own cookie, named `session`, which is signed but can be read by the
browser. Both work side by side, since the cookie of `http_session` is named
`sid`. What relies on `flask.session`, such as `flash`, still uses it, and
still needs a `SECRET_KEY`.

### With an ASGI framework

`http_session.asgi.SessionMiddleware` does the same for any ASGI application.
The session is in the `scope` of the request:

- It is read before the application is called: there is nothing to await in a
  view.
- With `autoload=False`, it is not: a view that needs it starts with
  `await request.scope['httpsession'].load()`. The other requests never reach
  the store, but they don't extend the life of the session either.
- It is saved when the response starts. As with WSGI, later changes are lost.
- The store is an `AsyncStore`, such as the `AsyncRedisStore` of
  `http_session_redis`, or any other `Store`, which is then used in threads.
- The session of a WebSocket can only be read: its changes are not saved.
- The event loop must be the one of `asyncio`.

FastAPI works as Starlette does. Sanic needs an ASGI server, such as `granian`
or `uvicorn`: its own server, the one of `app.run()`, doesn't use ASGI. The
session is then in `request.transport.scope['httpsession']`.

### With Starlette

```python
from pathlib import Path
from http_session import SignedCookieManager
from http_session.asgi import SessionMiddleware
from http_session_file import FileStore
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route


async def index(request):
    user = request.scope['httpsession'].get('user')
    return JSONResponse({'user': user})


async def login(request):
    data = await request.json()
    # Check the password here.
    session = request.scope['httpsession']
    session['user'] = data['user']
    session.renew()
    return RedirectResponse('/', status_code=303)


async def logout(request):
    session = request.scope['httpsession']
    session.clear()
    session.renew()
    return RedirectResponse('/', status_code=303)


manager = SignedCookieManager(
    FileStore(Path('sessions'), 3600), TTL=3600,
    secret='change me', salt='change me too')

app = Starlette(
    routes=[
        Route('/', index),
        Route('/login', login, methods=['POST']),
        Route('/logout', logout, methods=['POST']),
    ],
    middleware=[Middleware(SessionMiddleware, manager=manager, secure=False)],
)
```

With `scope_key='session'`, `request.session` gives the session too. It
replaces the `SessionMiddleware` of Starlette, which keeps the data in the
cookie: don't use both with this key.

### With BlackSheep

```python
from pathlib import Path
from blacksheep import Application, get, json, post, see_other
from http_session import SignedCookieManager
from http_session.asgi import SessionMiddleware
from http_session_file import FileStore

app = Application()


@get('/')
async def index(request):
    return json({'user': request.scope['httpsession'].get('user')})


@post('/login')
async def login(request):
    data = await request.json()
    # Check the password here.
    session = request.scope['httpsession']
    session['user'] = data['user']
    session.renew()
    return see_other('/')


@post('/logout')
async def logout(request):
    session = request.scope['httpsession']
    session.clear()
    session.renew()
    return see_other('/')


manager = SignedCookieManager(
    FileStore(Path('sessions'), 3600), TTL=3600,
    secret='change me', salt='change me too')
application = SessionMiddleware(app, manager, secure=False)
```

Give `application` to the server, and not `app`.

## Writing a store

| Method                     | Role                                                                                  |
| -------------------------- | ------------------------------------------------------------------------------------- |
| `get(sid)`                 | Return the session data, or `None` if unknown or expired. Required.                   |
| `set(sid, session)`        | Persist the session data. Required.                                                   |
| `clear(sid)`               | Empty the session. Required.                                                          |
| `delete(sid)`              | Remove the session. Required.                                                         |
| `touch(sid)`               | Extend the life of a session that was read but not modified. Does nothing by default. |
| `flush_expired_sessions()` | Remove the expired sessions. Optional.                                                |

The library itself only calls `get`, `set` and `touch`, and `delete` for the
previous sid of a renewed session. Expiring and removing the other stored data
is up to the store and the application: the `TTL` of the manager only applies
to the cookie.

### Writing the data

A store that keeps the sessions out of the process has to turn their data into
text or bytes. `http_session.Marshaller` is the protocol of what does it:
`dumps(data)` returns a `str` or `bytes`, and `loads(data)` reads it. The
modules `json`, `orjson` and `pickle` can be used as they are.

Prefer `json`, or `orjson` which is faster. Reading a `pickle` can run code:
whoever can write in the storage would control the application.

With `json` and `orjson`, the tuples are read back as lists. `json` turns the
keys that are integers into strings, and `orjson` refuses them. `json` refuses
the `datetime` and `UUID` values. `orjson` accepts them, but they are read back
as strings.

### In an event loop

`http_session.AsyncStore` is the base of the stores that are async. It has
the methods of `Store`, to be awaited: `get`, `set` and `delete` are required.
`http_session_redis` provides one.

Any other store can be used in threads, without blocking the loop:

```python
from http_session.aio import ThreadedStore

store = ThreadedStore(MemoryStore())
data = await store.get(sid)
```

The store must accept calls from several threads. They are those of
`asyncio.to_thread`, but a cancelled call still waits for its thread: a request
is never over while its session is being written.

[The ASGI middleware](#with-an-asgi-framework) uses both. `Session` alone and
the WSGI middleware refuse an `AsyncStore`: they can't wait for it.

A framework that has its own middleware can use `AsyncSession`. It is a
`Session`, but `load` and `persist` are awaited:

```python
from http_session.aio import AsyncSession

# The value of the cookie, or `None`. The store is not read yet.
session = manager.make_session(signed_sid, AsyncSession, store)
await session.load()  # Nothing can be read nor renewed before.
session['visits'] = session.get('visits', 0) + 1
if await session.persist():
    # It was saved, or only read: its life is extended, and that of the cookie.
    cookie = manager.cookie(session.sid, domain=None)
```

`persist` does nothing for a session that was not used, nor for a new one that
is empty. The `persist` of `Session` gives the same answer.

If the request is cancelled while a renewed session is persisted, the previous
one is still removed from the store.

## Options

`SignedCookieManager(store, secret, ...)`:

| Option            | Default   | Description                                                                                                                                                                                         |
| ----------------- | --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `salt`            | random    | Salt used to sign the cookie. **Set it in production**: with a random salt, sessions are lost on restart and are not shared between processes.                                                      |
| `digest`          | `'sha1'`  | Name of the `hashlib` algorithm used to sign.                                                                                                                                                       |
| `TTL`             | `300`     | Lifespan of the cookie, in seconds, renewed on each request. `None` or `0` disables the expiration and logs a warning: a stolen cookie then stays valid as long as its session exists in the store. |
| `cookie_name`     | `'sid'`   | Name of the cookie.                                                                                                                                                                                 |
| `session_factory` | `Session` | Callable creating the session, called as `factory(sid, store, new=...)`.                                                                                                                            |

`manager.middleware(app, ...)`:

| Option        | Default         | Description                                                       |
| ------------- | --------------- | ----------------------------------------------------------------- |
| `environ_key` | `'httpsession'` | Key of the session in the WSGI environ.                           |
| `secure`      | `True`          | Send the cookie over HTTPS only.                                  |
| `samesite`    | `'Lax'`         | `'Lax'`, `'Strict'` or `'None'`. `'None'` requires `secure=True`. |
| `httponly`    | `True`          | Hide the cookie from JavaScript.                                  |

`http_session.asgi.SessionMiddleware(app, manager, ...)` has the same options,
but these:

| Option      | Default         | Description                                                                                                 |
| ----------- | --------------- | ----------------------------------------------------------------------------------------------------------- |
| `scope_key` | `'httpsession'` | Key of the session in the ASGI scope, instead of `environ_key`.                                             |
| `domain`    | `None`          | By default, only the host that gave the cookie receives it. A domain shares it with all its subdomains.     |
| `autoload` | `True` | Read the session before calling the application. With `False`, `await session.load()` does it. |
| `session_factory` | `AsyncSession` | Callable creating the session, called as `factory(sid, store, new=...)`. The one of the manager is not used. |
