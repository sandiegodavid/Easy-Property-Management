"""FIN-008 transaction boundary."""

from typing import Protocol


class DepositUnitOfWork(Protocol):
    def read(self, operation): ...
    def write(self, operation): ...
