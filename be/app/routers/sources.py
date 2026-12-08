import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query

from app.deps import Scope
from app.schemas.sources import SourceCreate, SourceLink, SourceList, SourceListParams, SourceOut
from app.services import sources

router = APIRouter(prefix="/sources", tags=["sources"])

COLLECTION_WORKERS = 4
_executor = ThreadPoolExecutor(max_workers=COLLECTION_WORKERS, thread_name_prefix="collection")
_slots = BoundedSemaphore(COLLECTION_WORKERS)


@router.get("")
def list_sources(scope: Scope, params: Annotated[SourceListParams, Query()]) -> SourceList:
    return sources.list_sources(scope, params)


@router.post("", status_code=201)
def create_source(data: SourceCreate, scope: Scope, background_tasks: BackgroundTasks) -> SourceOut:
    return _launch(
        scope,
        background_tasks,
        lambda reserved: sources.create_source(scope, data, allow_start=reserved),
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
    )


@router.post("/{source_id}/collect", status_code=202)
def collect(source_id: UUID, scope: Scope, background_tasks: BackgroundTasks) -> SourceOut:
    return _launch(
        scope,
        background_tasks,
        lambda reserved: sources.start_collection(scope, source_id, allow_start=reserved),
    )


def _launch(
    scope: Scope,
    background_tasks: BackgroundTasks,
    start: Callable[[bool], tuple[SourceOut, UUID | None]],
) -> SourceOut:
    reserved = _slots.acquire(blocking=False)
    try:
        source, run_id = start(reserved)
        if run_id is not None:
            job = _executor.submit(sources.run_collection, scope.organization_id, source.id, run_id)
            job.add_done_callback(lambda _: _slots.release())
            reserved = False
            background_tasks.add_task(_wait_for_collection, job)
        return source
    finally:
        if reserved:
            _slots.release()


async def _wait_for_collection(job: Future[None]) -> None:
    await asyncio.wrap_future(job)
