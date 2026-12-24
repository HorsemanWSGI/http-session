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
application = manager.middleware(app, httponly=True)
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

## Writing a store

| Method                     | Role                                                                                  |
| -------------------------- | ------------------------------------------------------------------------------------- |
| `get(sid)`                 | Return the session data, or `None` if unknown or expired. Required.                   |
| `set(sid, session)`        | Persist the session data. Required.                                                   |
| `clear(sid)`               | Empty the session. Required.                                                          |
| `delete(sid)`              | Remove the session. Required.                                                         |
| `touch(sid)`               | Extend the life of a session that was read but not modified. Does nothing by default. |
| `flush_expired_sessions()` | Remove the expired sessions. Optional.                                                |

The library itself only calls `get`, `set` and `touch`. Expiring and
removing the stored data is up to the store and the application: the `TTL`
of the manager only applies to the cookie.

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
| `httponly`    | `False`         | Hide the cookie from JavaScript. `True` is recommended.           |
