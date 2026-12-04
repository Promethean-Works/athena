"""Lifecycle for command-line apps: detect, install, uninstall, update via argv jobs.

argv only; never a shell. The job streams output like the package managers do.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from athena.jobs import Job, run_or_fail


async def run_argv(job: Job, argv: list[str], cwd: Path | None = None) -> None:
    await run_or_fail(job, argv, cwd=cwd)


async def detect_installed(argv: list[str]) -> bool:
    """Run a detect command; True if it exits 0."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()
        return proc.returncode == 0
    except (FileNotFoundError, OSError):
        return False


def validate_argv(argv: list[str]) -> None:
    if not argv or not all(isinstance(x, str) and x.strip() for x in argv):
        raise ValueError("argv must be a non-empty list of non-empty strings")


async def install(job: Job, argv: list[str], cwd: Path | None = None) -> None:
    await run_argv(job, argv, cwd=cwd)


async def uninstall(job: Job, argv: list[str], cwd: Path | None = None) -> None:
    await run_argv(job, argv, cwd=cwd)


async def update(job: Job, argv: list[str], cwd: Path | None = None) -> None:
    await run_argv(job, argv, cwd=cwd)
