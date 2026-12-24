"""
The store prototype is a class abstraction. It is meant to be
subclassed as the inner workings can't be generic as they heavily depend
on the backend.
"""

import pytest
from http_session.meta import Store


def test_store_instance():

    with pytest.raises(TypeError):
        Store()

    assert Store.__abstractmethods__ == {'clear', 'delete', 'get', 'set'}


class DelegatingStore(Store):
    """Minimal subclass, that relies on the base implementation.
    """

    def get(self, sid):
        return super().get(sid)

    def set(self, sid, session):
        return super().set(sid, session)

    def clear(self, sid):
        return super().clear(sid)

    def delete(self, sid):
        return super().delete(sid)


def test_store_defaults():
    store = DelegatingStore()
    assert store.TTL is None

    # Touching is optional : by default, it does nothing.
    assert store.touch('a sid') is None

    # Flushing has to be explicitly implemented.
    with pytest.raises(NotImplementedError):
        store.flush_expired_sessions()


@pytest.mark.parametrize('method, args', [
    ('get', ('a sid',)),
    ('set', ('a sid', {})),
    ('clear', ('a sid',)),
    ('delete', ('a sid',)),
])
def test_store_base_methods_are_not_implemented(method, args):
    with pytest.raises(NotImplementedError):
        getattr(DelegatingStore(), method)(*args)
