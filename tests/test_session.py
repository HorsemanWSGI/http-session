"""
The session prototype provides a base implementation of an
HTTP Session based  Mapping type.

The session object assumes that the data is presented as a mapping
and handles it accordingly.
"""
import pytest
from http_session.session import Session


def test_session_creation(store):
    """The `new` flag is set to mark the session has a brand new : it does
    not exist in store. Since it's a new session, it's marked as dirty to
    be persisted through the 'modified' attribute.

    `_data` is lazily loaded hence not using the accessor should yield
    a None value.
    """
    session = Session('a sid', store, new=True)
    assert session.accessed is False
    assert session.modified is False
    assert session._data is None

    assert session.data == {}
    assert session._data is not None
    assert session.accessed is True

    # No session yet as we didn't persist
    assert list(store) == []

    # Persisting and checks
    session.save()
    session.persist()
    assert list(store) == ['a sid']


def test_session_attribution(store):
    session = Session('a sid', store, new=True)
    session.persist()

    assert session.data == {}
    assert session.modified is False

    session['my var'] = 12
    assert session.modified is True

    assert session.data == {'my var': 12}
    assert list(session) == list(session.keys()) == ['my var']
    assert list(session.values()) == [12]
    assert session.get('my var') == 12
    assert session.get('unknown') is None
    assert session.get('unknown', ...) is ...


def test_session_persistence(store):
    # we created a new session
    session = Session('a sid', store, new=True)
    session.persist(force=True)

    # we continue an existing session
    # Accessing directly the data doesn't trigger the flag value setting
    session = Session('a sid', store)
    session.data['my var'] = 12
    assert session.modified is False

    # A persistence without a force flag, when not mofidied
    # will just trigged a 'touch' update
    session.persist()
    store.touch.assert_called_once_with('a sid')
    store.touch.reset_mock()
    assert store.get('a sid') == {}

    # A forced persistence will do an overriding write
    session.persist(force=True)
    assert store.get('a sid') == {'my var': 12}

    # Another way to do it is to mark it for save
    session = Session('a sid', store)
    session.data['other var'] = 42
    assert session.modified is False

    session.save()
    assert session.modified is True

    session.persist()
    assert store.get('a sid') == {'other var': 42, 'my var': 12}


def test_session_clear(store):
    session = Session('a sid', store, new=True)
    session['my var'] = 12
    session.persist()
    assert store.get('a sid') == {'my var': 12}

    session.clear()
    assert session.data == {}
    assert session.modified is True
    session.persist()
    assert store.get('a sid') == {}


def test_session_mapping(store):
    store.set('a sid', {'name': 'John', 'age': 42})
    session = Session('a sid', store)

    assert session['name'] == 'John'
    assert len(session) == 2
    assert 'name' in session
    assert 'unknown' not in session
    assert session.has_key('name') is True
    assert session.has_key('unknown') is False
    assert repr(session) == "{'name': 'John', 'age': 42}"
    with pytest.raises(KeyError):
        session['unknown']

    # Reading is an access, not a modification
    assert session.accessed is True
    assert session.modified is False


def test_session_deletion(store):
    store.set('a sid', {'name': 'John', 'age': 42})
    session = Session('a sid', store)

    # A failed deletion is not a modification
    with pytest.raises(KeyError):
        del session['unknown']
    assert session.modified is False

    del session['name']
    assert session.modified is True
    assert session.data == {'age': 42}

    # The store is only updated when persisting
    assert store.get('a sid') == {'name': 'John', 'age': 42}
    session.persist()
    assert store.get('a sid') == {'age': 42}
    assert session.modified is False


def test_session_missing_from_store(store):
    """The session is known by the client but the store has no data for it,
    typically because it expired.
    """
    session = Session('a sid', store)
    assert session.new is False
    assert session.data == {}
    assert list(store) == []


def test_new_session_ignores_store(store):
    store.set('a sid', {'name': 'John'})
    session = Session('a sid', store, new=True)
    assert session.data == {}


def test_new_session_unmodified_persistence(store):
    """A new session that was read but not modified is neither
    written nor touched.
    """
    session = Session('a sid', store, new=True)
    assert session.get('name') is None
    session.persist()
    assert list(store) == []
    store.touch.assert_not_called()
