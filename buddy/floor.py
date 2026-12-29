"""Who answers when several microphones hear the same "Hey Bob": the desk box you're nearest to, which hears you loudest."""

import asyncio
import time

_WAIT = 0.35  # seconds for others to report it too. In tests, boxes noticed within 0.16 of each other
_SAME = 1.5  # seconds in which another "Hey Bob" is taken for a late report of the same one


class Floor:
    def __init__(self) -> None:
        self.microphones = 0  # how many are listening for "Hey Bob" right now
        self._claims: dict[object, tuple] = {}
        self._started = -_SAME
        self._winner: asyncio.Future | None = None

    async def claim(self, who: object, box: bool, loudness: float) -> bool:
        """Someone said "Hey Bob" to `who`. Should it answer?

        Boxes go before web pages: browsers turn quiet voices up, so their loudness says nothing about distance.
        """
        if self.microphones < 2:
            return True
        now = time.monotonic()
        if self._winner is None or self._winner.done():
            if now - self._started < _SAME:
                return False
            self._started, self._claims = now, {}
            self._winner = asyncio.get_running_loop().create_future()
            asyncio.get_running_loop().call_later(_WAIT, self._decide, self._winner)
        self._claims[who] = box, loudness
        return await asyncio.shield(self._winner) is who

    def _decide(self, winner: asyncio.Future) -> None:
        winner.set_result(max(self._claims, key=self._claims.get))
