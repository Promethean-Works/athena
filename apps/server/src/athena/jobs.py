"""Background jobs for long operations (pulls, compose up, starting a runtime).

A job collects output lines and a final status. Clients follow it over Server-Sent
Events. Jobs live in memory: a restart forgets them, which is fine for progress
reporting. Durable records of who did what go to the audit log.
"""

import asyncio
import contextlib
import json
import logging
import secrets
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

JobStatus = Literal["running", "succeeded", "failed"]
MAX_LINES = 5000
KEEP_FINISHED = 100


class JobProgress(BaseModel):
    fraction: float | None = None
    """0 to 1, or None when the total isn't known yet."""
    text: str = ""


class JobOut(BaseModel):
    id: str
    title: str
    status: JobStatus
    lines: list[str] = Field(default_factory=list)
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    progress: JobProgress | None = None
    cancellable: bool = False
    """POST /api/jobs/{id}/cancel stops it."""


class Job:
    def __init__(
        self,
        title: str,
        cancellable: bool = False,
        user_visible: bool = False,
        owner_id: int | None = None,
    ) -> None:
        self.id = secrets.token_hex(8)
        self.title = title
        self.status: JobStatus = "running"
        self.lines: list[str] = []
        self.error: str | None = None
        self.started_at = datetime.now(UTC)
        self.finished_at: datetime | None = None
        self.progress: JobProgress | None = None
        self.cancellable = cancellable
        self.user_visible = user_visible
        """Whether a signed-in user who isn't an admin may read it. Off unless the route that
        started the job is open to plain users: install and restore logs are for admins."""
        self.owner_id = owner_id
        """With `user_visible`, set it to keep the job to the user who started it (and
        admins): a file transfer's title and log name that user's files. Unset, every
        signed-in user may read it (app start/stop: apps are shared)."""
        self.cancel_hook: Callable[[], Awaitable[None]] | None = None
        """Called by `cancel()` to stop the work in progress. The body also checks
        `cancelled` between steps."""
        self.cancelled = False
        self._progress_version = 0
        self._changed = asyncio.Condition()

    def out(self) -> JobOut:
        return JobOut(
            id=self.id,
            title=self.title,
            status=self.status,
            lines=list(self.lines),
            error=self.error,
            started_at=self.started_at,
            finished_at=self.finished_at,
            progress=self.progress,
            cancellable=self.cancellable and self.status == "running",
        )

    async def log(self, line: str) -> None:
        async with self._changed:
            self.lines.append(line.rstrip("\r\n"))
            if len(self.lines) > MAX_LINES:
                del self.lines[: len(self.lines) - MAX_LINES]
            self._changed.notify_all()

    async def set_progress(self, fraction: float | None, text: str) -> None:
        async with self._changed:
            if fraction is not None:
                fraction = min(max(fraction, 0.0), 1.0)
            self.progress = JobProgress(fraction=fraction, text=text)
            self._progress_version += 1
            self._changed.notify_all()

    async def cancel(self) -> bool:
        """Ask the job to stop. False if it can't be stopped or has already finished."""
        if not self.cancellable or self.status != "running":
            return False
        self.cancelled = True
        if self.cancel_hook is not None:
            await self.cancel_hook()
        return True

    async def finish(self, error: str | None = None) -> None:
        async with self._changed:
            self.status = "failed" if error else "succeeded"
            self.error = error
            self.finished_at = datetime.now(UTC)
            self._changed.notify_all()

    async def wait(self) -> None:
        """Return once the job has finished (the assistant waits for the jobs it starts)."""
        async with self._changed:
            await self._changed.wait_for(lambda: self.status != "running")

    async def events(self) -> AsyncIterator[str]:
        """SSE stream: every line so far, then new lines and `progress` updates, then a
        final `status` event."""
        sent = 0
        progress_sent = 0
        while True:
            async with self._changed:
                if (
                    sent >= len(self.lines)
                    and progress_sent == self._progress_version
                    and self.status == "running"
                ):
                    await self._changed.wait()
                new = self.lines[sent:]
                sent = len(self.lines)
                progress = self.progress if progress_sent != self._progress_version else None
                progress_sent = self._progress_version
                done = self.status != "running"
            for line in new:
                yield f"event: log\ndata: {json.dumps(line)}\n\n"
            if progress is not None:
                yield f"event: progress\ndata: {progress.model_dump_json()}\n\n"
            if done:
                payload = {"status": self.status, "error": self.error}
                yield f"event: status\ndata: {json.dumps(payload)}\n\n"
                return

    async def run_command(
        self,
        argv: list[str],
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> int:
        """Run a command, streaming its combined output into the job. Returns the exit code.

        `stdin` is written once and then closed (a password for `sudo -S`); it is never logged.
        """
        await self.log(f"$ {' '.join(argv)}")
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
                env=dict(env) if env is not None else None,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            await self.log(f"error: {exc}")
            return -1
        assert proc.stdout is not None
        if stdin is not None and proc.stdin is not None:
            proc.stdin.write(stdin.encode())
            with contextlib.suppress(ConnectionError, OSError):
                await proc.stdin.drain()
            proc.stdin.close()
        async for raw in proc.stdout:
            await self.log(raw.decode(errors="replace"))
        return await proc.wait()


JobBody = Callable[[Job], Awaitable[None]]


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def start(
        self,
        title: str,
        body: JobBody,
        cancellable: bool = False,
        user_visible: bool = False,
        owner_id: int | None = None,
    ) -> Job:
        """Run `body(job)` in the background. Raise inside it (or return) to finish.
        A `cancellable` body stops when `job.cancelled` is set (see `Job.cancel`)."""
        job = Job(title, cancellable, user_visible, owner_id)
        self._jobs[job.id] = job
        self._prune()

        async def runner() -> None:
            try:
                await body(job)
            except Exception as exc:
                log.exception("job %s (%s) failed", job.id, title)
                await job.finish(str(exc) or exc.__class__.__name__)
            else:
                if job.status == "running":
                    await job.finish()

        task = asyncio.create_task(runner())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def running(self) -> list[Job]:
        return [j for j in self._jobs.values() if j.status == "running"]

    def _prune(self) -> None:
        finished = [j for j in self._jobs.values() if j.status != "running"]
        for job in sorted(finished, key=lambda j: j.started_at)[:-KEEP_FINISHED]:
            self._jobs.pop(job.id, None)


class CommandFailedError(RuntimeError):
    pass


async def run_or_fail(
    job: Job,
    argv: list[str],
    what: str,
    env: Mapping[str, str] | None = None,
    stdin: str | None = None,
) -> None:
    code = await job.run_command(argv, env=env, stdin=stdin)
    if code != 0:
        raise CommandFailedError(f"{what} failed (exit code {code})")
