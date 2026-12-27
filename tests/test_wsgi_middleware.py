import uuid
import pytest
from http_session.cookie import SignedCookieManager
from unittest.mock import patch
from freezegun import freeze_time
from webtest import TestApp as WebApp


def uuid_generator(count = 0):
    while True:
        yield uuid.UUID(int=count)
        count += 1


def mock_uuid(generator):
    def uuid_patch():
        return next(generator)
    return uuid_patch


def noop(environ, start_response):
    start_response('200 OK', [('Content-Type', 'text/plain')])
    return [b"Hello World!\n"]


def app(environ, start_response):
    session = environ['httpsession']
    if 'test' not in session:
        session['test'] = 42
        session.save()
        start_response('200 OK', [('Content-Type', 'text/plain')])
        return [b"I set a new value!\n"]
    start_response('200 OK', [('Content-Type', 'text/plain')])
    return [b"I did nothing!\n"]


def test_wsgi_middleware_nothing_happens(store):
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(manager.middleware(noop))
    response = wsgiapp.get('/')
    assert response.headers.get('Set-Cookie') is None

    cookie = (
        "sid=00000000-0000-0000-0000-000000000000"
        ".YXxEsA.X2CUHMwIkHhoI3mJG7DOyWaDAjs; "
        "Expires=Fri, 29 Oct 2021 19:05:00 GMT; "
        "Domain=localhost; Path=/; Secure; HttpOnly; SameSite=Lax"
    )
    with freeze_time('2021-10-29 19:02:00'):
        response = wsgiapp.get('/', headers={'Cookie': cookie})
    assert response.headers.get('Set-Cookie') == (
        "sid=00000000-0000-0000-0000-000000000000"
        ".YXxFKA.F1O1sUOTE3sHHrjv3tcmrO6CZ9Y; "
        "Expires=Fri, 29 Oct 2021 19:07:00 GMT; "
        "Domain=localhost; Path=/; Secure; HttpOnly; SameSite=Lax"
    )


@patch('uuid.uuid4', mock_uuid(uuid_generator()))
def test_wsgi_middleware_save(store):
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(manager.middleware(app))

    with freeze_time('2021-10-29 19:00:00'):
        response = wsgiapp.get('/')

    assert response.body == b'I set a new value!\n'
    cookie = response.headers.get('Set-Cookie')
    assert cookie == (
        "sid=00000000-0000-0000-0000-000000000000"
        ".YXxEsA.X2CUHMwIkHhoI3mJG7DOyWaDAjs; "
        "Expires=Fri, 29 Oct 2021 19:05:00 GMT; "
        "Domain=localhost; Path=/; Secure; HttpOnly; SameSite=Lax"
    )

    with freeze_time('2021-10-29 19:02:00'):
        response = wsgiapp.get('/', headers={'Cookie': cookie})

    assert response.body == b'I did nothing!\n'
    assert response.headers.get('Set-Cookie') == (
        "sid=00000000-0000-0000-0000-000000000000"
        ".YXxFKA.F1O1sUOTE3sHHrjv3tcmrO6CZ9Y; "
        "Expires=Fri, 29 Oct 2021 19:07:00 GMT; "
        "Domain=localhost; Path=/; Secure; HttpOnly; SameSite=Lax"
    )

    with freeze_time('2021-10-29 19:10:00'):
        response = wsgiapp.get('/', headers={'Cookie': cookie})
    assert response.headers.get('Set-Cookie') == (
        "sid=00000000-0000-0000-0000-000000000001"
        ".YXxHCA.NXZRXgDkqBo3Tny1HyliOiQ53kM; "
        "Expires=Fri, 29 Oct 2021 19:15:00 GMT; "
        "Domain=localhost; Path=/; Secure; HttpOnly; SameSite=Lax"
    )


@patch('uuid.uuid4', mock_uuid(uuid_generator()))
def test_wsgi_middleware_parameters(store):
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(manager.middleware(
        app, samesite='None', httponly=False))

    with freeze_time('2021-10-29 19:00:00'):
        response = wsgiapp.get('/')

    assert response.body == b'I set a new value!\n'
    cookie = response.headers.get('Set-Cookie')
    assert cookie == (
        "sid=00000000-0000-0000-0000-000000000000"
        ".YXxEsA.X2CUHMwIkHhoI3mJG7DOyWaDAjs; "
        "Expires=Fri, 29 Oct 2021 19:05:00 GMT; "
        "Domain=localhost; Path=/; Secure; SameSite=None"
    )


def test_wsgi_middleware_new_session_unmodified(store):
    """Reading a new session creates neither a cookie nor a stored session.
    """
    def reader(environ, start_response):
        assert environ['httpsession'].get('test') is None
        return noop(environ, start_response)

    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    response = WebApp(manager.middleware(reader)).get('/')
    assert 'Set-Cookie' not in response.headers
    assert list(store) == []


def test_wsgi_middleware_session_data(store):
    """The data written during a request is available in the next one.
    """
    def counter(environ, start_response):
        session = environ['httpsession']
        session['count'] = session.get('count', 0) + 1
        start_response('200 OK', [('Content-Type', 'text/plain')])
        return [str(session['count']).encode()]

    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = manager.middleware(counter)

    response = WebApp(wsgiapp).get('/')
    assert response.body == b'1'
    cookie = response.headers['Set-Cookie']
    sid = manager.get_id(cookie)
    assert store.get(sid) == {'count': 1}

    response = WebApp(wsgiapp).get('/', headers={'Cookie': cookie})
    assert response.body == b'2'
    assert manager.get_id(response.headers['Set-Cookie']) == sid
    assert store.get(sid) == {'count': 2}

    # Another client has its own session
    response = WebApp(wsgiapp).get('/')
    assert response.body == b'1'
    assert manager.get_id(response.headers['Set-Cookie']) != sid


def test_wsgi_middleware_touch(store):
    """A session that is read but not modified is kept alive.
    """
    store.set('a sid', {'test': 42})
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(manager.middleware(app))
    response = wsgiapp.get('/', headers={'Cookie': manager.cookie('a sid')})
    assert response.body == b'I did nothing!\n'
    store.touch.assert_called_once_with('a sid')
    assert store.get('a sid') == {'test': 42}


def test_wsgi_middleware_forged_cookie(store):
    store.set('a sid', {'test': 42})
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    forger = SignedCookieManager(store, secret='guess', salt="pepper")
    wsgiapp = WebApp(manager.middleware(app))
    response = wsgiapp.get('/', headers={'Cookie': forger.cookie('a sid')})

    # The existing session was not used
    assert response.body == b'I set a new value!\n'
    assert manager.get_id(response.headers['Set-Cookie']) != 'a sid'


def test_wsgi_middleware_environ_key(store):

    def custom(environ, start_response):
        assert 'httpsession' not in environ
        environ['custom.session']['test'] = 42
        return noop(environ, start_response)

    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(manager.middleware(custom, environ_key='custom.session'))
    response = wsgiapp.get('/')
    sid = manager.get_id(response.headers['Set-Cookie'])
    assert store.get(sid) == {'test': 42}


def test_wsgi_middleware_cookie_scope(store):
    """The cookie is bound to the host, without the port, and to the
    path the application is mounted on.
    """
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(
        manager.middleware(app, secure=False, samesite='Strict'),
        extra_environ={
            'HTTP_HOST': 'example.com:8080',
            'SCRIPT_NAME': '/app'
        }
    )
    response = wsgiapp.get('/app/')
    attributes = response.headers['Set-Cookie'].split('; ')[1:]
    assert attributes[0].startswith('Expires=')
    assert attributes[1:] == [
        'Domain=example.com', 'Path=/app', 'HttpOnly', 'SameSite=Strict']


@pytest.mark.parametrize('host', ['[::1]', '[::1]:8080', '[2001:db8::1]:80'])
def test_wsgi_middleware_ipv6_host(store, host):
    """The cookie has no domain : it is bound to the exact host.
    """
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    wsgiapp = WebApp(
        manager.middleware(app), extra_environ={'HTTP_HOST': host})
    response = wsgiapp.get('/')
    cookie = response.headers['Set-Cookie']
    attributes = cookie.split('; ')[1:]
    assert attributes[0].startswith('Expires=')
    assert attributes[1:] == ['Path=/', 'Secure', 'HttpOnly', 'SameSite=Lax']
    assert manager.get_id(cookie) in list(store)


def test_wsgi_middleware_start_response(store):
    """The status, the headers and the exception info are transmitted.
    """
    exc_info = (ValueError, ValueError('failure'), None)
    called = []

    def failing(environ, start_response):
        environ['httpsession']['test'] = 42
        start_response(
            '500 Internal Server Error', [('X-Test', 'yes')], exc_info)
        return [b'failure']

    def start_response(status, headers, exc_info=None):
        called.append((status, headers, exc_info))

    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    environ = {'HTTP_HOST': 'localhost', 'SCRIPT_NAME': ''}
    body = manager.middleware(failing)(environ, start_response)
    assert body == [b'failure']

    (status, headers, info), = called
    assert status == '500 Internal Server Error'
    assert info is exc_info
    assert [name for name, value in headers] == ['X-Test', 'Set-Cookie']


def test_wsgi_middleware_renew(store):
    """The cookie has the new sid, and the previous one gives nothing.
    """
    def renewer(environ, start_response):
        environ['httpsession'].renew()
        return noop(environ, start_response)

    store.set('a sid', {'test': 42})
    manager = SignedCookieManager(store, secret='mysecret', salt="pepper")
    previous = manager.cookie('a sid')
    response = WebApp(manager.middleware(renewer)).get(
        '/', headers={'Cookie': previous})

    cookie = response.headers['Set-Cookie']
    sid = manager.get_id(cookie)
    assert sid != 'a sid'
    assert list(store) == [sid]
    assert manager.get_session(cookie).data == {'test': 42}
    assert manager.get_session(previous).data == {}
