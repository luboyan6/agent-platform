"""Bounded, process-local scan snapshots; no financial values enter logs or disk."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.models import ExecutionResult, PlanResult, ScanProgress

logger = logging.getLogger(__name__)


@dataclass
class Snapshot:
    interface: str
    filters: dict[str, dict[str, str]]
    created: float
    started_at: str
    records: list[bytes] = field(default_factory=list, repr=False)
    ids: set[str] = field(default_factory=set, repr=False)
    detail_counts: dict[str, int] = field(default_factory=dict)
    status: str = "running"
    error_code: str | None = None
    task: asyncio.Task | None = field(default=None, repr=False)
    expiry: asyncio.TimerHandle | None = field(default=None, repr=False)


class ScanStore:
    MAX_SCANS = 4
    MAX_BYTES = 8 * 1024 * 1024
    MAX_PAGES = 200
    SCAN_SECONDS = 120
    TTL_SECONDS = 600

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._entries: dict[str, Snapshot] = {}
        self._bytes = 0
        self._tasks: set[asyncio.Task] = set()
        self._worker = asyncio.Semaphore(1)

    def _expire(self):
        for key, entry in list(self._entries.items()):
            if self._clock() - entry.created >= self.TTL_SECONDS:
                self._bytes -= sum(map(len, entry.records))
                if entry.task is not None:
                    entry.task.cancel()
                if entry.expiry is not None:
                    entry.expiry.cancel()
                del self._entries[key]

    def get(self, scan_id: str, interface: str) -> Snapshot:
        self._expire()
        entry = self._entries.get(scan_id)
        if entry is None or entry.interface != interface:
            raise BudgetError("SCAN_NOT_FOUND")
        return entry

    def _append(self, entry: Snapshot, result: PlanResult | ExecutionResult):
        if len(result.full_records) > 1:
            raise BudgetError("INVALID_UPSTREAM_RESPONSE")
        if not result.full_records:
            entry.status = "complete"
            return
        record = result.full_records[0]
        identifier = record.mainTable.source_id
        if not identifier or identifier in entry.ids:
            raise BudgetError("SCAN_UNSTABLE")
        encoded = json.dumps(record.model_dump(mode="json", exclude_unset=True), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if self._bytes + len(encoded) > self.MAX_BYTES:
            raise BudgetError("SCAN_CAPACITY_EXCEEDED")
        entry.records.append(encoded)
        entry.ids.add(identifier)
        self._bytes += len(encoded)
        for node in ("detail1", "detail2", "detail3"):
            rows = getattr(record, node, None)
            if rows is not None:
                entry.detail_counts[node] = entry.detail_counts.get(node, 0) + len(rows)

    def start(self, result: PlanResult | ExecutionResult, fetch: Callable[[int], Awaitable[PlanResult | ExecutionResult]]) -> str:
        self._expire()
        if len(self._entries) >= self.MAX_SCANS:
            raise BudgetError("SCAN_CAPACITY_EXCEEDED")
        entry = Snapshot(result.source.interface, result.applied_filters, self._clock(), datetime.now(UTC).isoformat())
        self._append(entry, result)
        key = secrets.token_urlsafe(24)
        self._entries[key] = entry
        entry.expiry = asyncio.get_running_loop().call_later(self.TTL_SECONDS, self._expire)
        if entry.status == "running":
            entry.task = asyncio.create_task(self._run(entry, fetch))
            self._tasks.add(entry.task)
            entry.task.add_done_callback(self._tasks.discard)
        return key

    async def _run(self, entry: Snapshot, fetch: Callable[[int], Awaitable[PlanResult | ExecutionResult]]):
        try:
            async with asyncio.timeout(self.SCAN_SECONDS):
                for page in range(2, self.MAX_PAGES + 1):
                    # One background OA read at a time; foreground calls keep spare capacity.
                    async with self._worker:
                        result = await fetch(page)
                    self._append(entry, result)
                    if entry.status == "complete":
                        return
                raise BudgetError("SCAN_PAGE_LIMIT")
        except TimeoutError:
            entry.status, entry.error_code = "failed", "SCAN_TIMEOUT"
        except BudgetError as error:
            entry.status, entry.error_code = "failed", str(error)
        except Exception as error:
            entry.status, entry.error_code = "failed", "SCAN_INTERNAL_ERROR"
            logger.error("Background budget scan failed: exception_type=%s", type(error).__name__)

    def progress(self, key: str, entry: Snapshot) -> ScanProgress:
        return ScanProgress(
            scan_id=key,
            status=entry.status,
            scanned_records=len(entry.records),
            detail_counts=dict(entry.detail_counts),
            started_at=entry.started_at,
            error_code=entry.error_code,
            snapshot_consistent=False,
        )

    async def aclose(self):
        tasks = list(self._tasks)
        for entry in self._entries.values():
            if entry.expiry is not None:
                entry.expiry.cancel()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._entries.clear()
        self._bytes = 0
