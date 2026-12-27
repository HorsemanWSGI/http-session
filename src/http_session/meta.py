import typing as t
from abc import ABC, abstractmethod


SessionData = t.MutableMapping[str, t.Any]


class Marshaller(t.Protocol):
    """What a store needs to write the data of a session, and to read it.
    The modules `json`, `orjson` and `pickle` can be used as they are.
    """

    def dumps(self, data: t.Any, /) -> t.Union[str, bytes]:
        ...

    def loads(self, data: t.Any, /) -> t.Any:
        """Receives what `dumps` returned. A store that only keeps bytes
        gives a `str` back as UTF-8 `bytes`.
        """
        ...


class Store(ABC):
    """Session store abstraction.
    """
    TTL: t.Optional[int] = None

    def touch(self, sid: str) -> None:
        """This method is similar to the `touch` unix command.
        It will update the timestamps, if that makes sense in the
        context of the session. Example of uses : file, cookie, jwt...
        """
        pass

    def flush_expired_sessions(self) -> None:
        """This method removes all the expired sessions.
        Implement if that makes sense in your store context.
        This method should be called as part of a scheduling,
        since it can be very costy.
        """
        raise NotImplementedError

    @abstractmethod
    def get(self, sid: str) -> t.Optional[SessionData]:
        raise NotImplementedError

    @abstractmethod
    def set(self, sid: str, session: SessionData) -> None:
        raise NotImplementedError

    @abstractmethod
    def clear(self, sid: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete(self, sid: str) -> None:
        raise NotImplementedError


class AsyncStore(ABC):
    """The methods of a `Store`, to be awaited.
    """
    TTL: t.Optional[int] = None

    async def touch(self, sid: str) -> None:
        """Extend the life of a session that was only read.
        """

    async def flush_expired_sessions(self) -> None:
        """Remove all the expired sessions.
        Implement if that makes sense in your store context.
        """
        raise NotImplementedError

    async def clear(self, sid: str) -> None:
        """Empty the session. By default, it is deleted.
        """
        await self.delete(sid)

    @abstractmethod
    async def get(self, sid: str) -> t.Optional[SessionData]:
        raise NotImplementedError

    @abstractmethod
    async def set(self, sid: str, session: SessionData) -> None:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, sid: str) -> None:
        raise NotImplementedError
