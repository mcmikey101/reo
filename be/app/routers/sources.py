import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from threading import Lock
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query, Response

from app.deps import Scope
from app.schemas.sources import SourceCreate, SourceLink, SourceList, SourceListParams, SourceOut
from app.services import sources

router = APIRouter(prefix="/sources", tags=["sources"])


class _SourceWorkers:
    def __init__(self, limit: int, name: str) -> None:
        self._limit = limit
        self._executor = ThreadPoolExecutor(max_workers=limit, thread_name_prefix=name)
        self._lock = Lock()
        self._outstanding = 0
        self._queued: set[tuple[UUID, UUID]] = set()

    def reserve(self) -> bool:
        with self._lock:
            if self._outstanding >= self._limit:
                return False
            self._outstanding += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._outstanding -= 1

    def submit(self, run: Callable[[], object]) -> Future[object]:
        job = self._executor.submit(run)
        job.add_done_callback(lambda _: self.release())
        return job

    def enqueue_analysis(self, organization_id: UUID, source_id: UUID) -> Future[object] | None:
        key = (organization_id, source_id)
        with self._lock:
            if key in self._queued:
                return None
            self._queued.add(key)
            self._outstanding += 1

        def run() -> None:
            with self._lock:
                self._queued.remove(key)
            sources.run_collected_analysis(organization_id, source_id)

        try:
            return self.submit(run)
        except RuntimeError:
            with self._lock:
                self._queued.remove(key)
                self._outstanding -= 1
            raise


_collection_workers = _SourceWorkers(4, "collection")
_analysis_workers = _SourceWorkers(4, "source-analysis")


@router.get("")
def list_sources(scope: Scope, params: Annotated[SourceListParams, Query()]) -> SourceList:
    return sources.list_sources(scope, params)


@router.post("", status_code=201)
def create_source(data: SourceCreate, scope: Scope, background_tasks: BackgroundTasks) -> SourceOut:
    return _launch(
        scope,
        background_tasks,
        lambda reserved: sources.create_source(scope, data, allow_start=reserved),
        _collection_workers,
        _collect_and_enqueue_analysis,
    )


@router.get("/{source_id}")
def get_source(source_id: UUID, scope: Scope) -> SourceOut:
    return sources.get_source(scope, source_id)


@router.patch("/{source_id}", status_code=202)
def replace_source_url(
    source_id: UUID, data: SourceLink, scope: Scope, background_tasks: BackgroundTasks
) -> SourceOut:
    return _launch(
        scope,
        background_tasks,
        lambda reserved: sources.replace_source_url(
            scope, source_id, data.url, allow_start=reserved
        ),
        _collection_workers,
        _collect_and_enqueue_analysis,
    )


@router.post("/{source_id}/collect", status_code=202)
def collect(source_id: UUID, scope: Scope, background_tasks: BackgroundTasks) -> SourceOut:
    return _launch(
        scope,
        background_tasks,
        lambda reserved: sources.start_collection(scope, source_id, allow_start=reserved),
        _collection_workers,
        _collect_and_enqueue_analysis,
    )


@router.post(
    "/{source_id}/analysis",
    responses={202: {"model": SourceOut, "description": "Анализ выполняется"}},
)
def start_analysis(
    source_id: UUID, scope: Scope, background_tasks: BackgroundTasks, response: Response
) -> SourceOut:
    source = _launch(
        scope,
        background_tasks,
        lambda reserved: sources.start_source_analysis(scope, source_id, allow_start=reserved),
        _analysis_workers,
        sources.run_source_analysis,
    )
    if source.analysis is not None and source.analysis.status == "running":
        response.status_code = 202
    return source


def _launch(
    scope: Scope,
    background_tasks: BackgroundTasks,
    start: Callable[[bool], tuple[SourceOut, UUID | None]],
    workers: _SourceWorkers,
    run: Callable[[UUID, UUID, UUID], object],
) -> SourceOut:
    reserved = workers.reserve()
    try:
        source, run_id = start(reserved)
        if run_id is not None:
            job = workers.submit(partial(run, scope.organization_id, source.id, run_id))
            reserved = False
            background_tasks.add_task(_wait_for_source_job, job)
        return source
    finally:
        if reserved:
            workers.release()


def _collect_and_enqueue_analysis(
    organization_id: UUID, source_id: UUID, run_id: UUID
) -> Future[object] | None:
    if sources.run_collection(organization_id, source_id, run_id):
        return _analysis_workers.enqueue_analysis(organization_id, source_id)
    return None


async def _wait_for_source_job(job: Future[object]) -> None:
    analysis = await asyncio.shield(asyncio.wrap_future(job))
    if isinstance(analysis, Future):
        await asyncio.shield(asyncio.wrap_future(analysis))
