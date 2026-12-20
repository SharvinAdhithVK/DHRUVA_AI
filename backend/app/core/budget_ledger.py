"""
Application-level provider budget ledger and concurrency semaphore (HB §09, §14).
Fails closed when daily budget or concurrent inference cap is exceeded.
"""

import asyncio
import threading
from datetime import UTC, date, datetime

from app.core.config import settings


class BudgetExceededError(RuntimeError):
    """Raised when daily model budget is exhausted."""


class BudgetLedger:
    """Thread-safe daily USD reservation ledger + async concurrency gate."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day: date = datetime.now(tz=UTC).date()
        self._spent_usd: float = 0.0
        self._semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_LLM)

    def _roll_day_if_needed(self) -> None:
        today = datetime.now(tz=UTC).date()
        if today != self._day:
            self._day = today
            self._spent_usd = 0.0

    def reserve(self, estimated_usd: float) -> None:
        """Reserve budget atomically; raise BudgetExceededError if cap exceeded."""
        with self._lock:
            self._roll_day_if_needed()
            if self._spent_usd + estimated_usd > settings.DAILY_MODEL_BUDGET_USD:
                raise BudgetExceededError(
                    f"Daily model budget (${settings.DAILY_MODEL_BUDGET_USD:.2f}) exceeded."
                )
            self._spent_usd += max(0.0, estimated_usd)

    def status(self) -> dict:
        with self._lock:
            self._roll_day_if_needed()
            return {
                "day": self._day.isoformat(),
                "spent_usd": round(self._spent_usd, 6),
                "daily_limit_usd": settings.DAILY_MODEL_BUDGET_USD,
                "remaining_usd": round(
                    max(0.0, settings.DAILY_MODEL_BUDGET_USD - self._spent_usd), 6
                ),
            }

    @property
    def semaphore(self) -> asyncio.Semaphore:
        return self._semaphore


budget_ledger = BudgetLedger()
