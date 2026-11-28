"""File manager: locations, listing, text editing, downloads, chunked uploads, and
folder, rename, delete, copy and move operations (docs/design/files.md).

Every path is a location id plus a `/`-separated path inside it; athena.files.paths
keeps it there. Only admins add, change or remove locations.
"""

import asyncio
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from athena import audit
from athena.auth.deps import Authed, DbSession, require_admin
from athena.db.models import FileLocation, User
from athena.files import locations, ops
from athena.files.ops import FileEntry, Listing, OnConflict, TextFile
from athena.files.paths import (
    BadPath,
    Conflict,
    FileError,
    available_name,
    check_new_name,
    existing_entry,
    protect,
    resolve,
    root_of,
)
from athena.jobs import Job, JobManager, JobOut

router = APIRouter(prefix="/files", tags=["files"])


async def keep_athena_files_private(request: Request) -> None:
    """Dependency for routes used by public share visitors: Athena's data folder stays
    closed. Async and never reset: it must set the rule in the request's own task, and a
    streamed zip is read after the endpoint returns. Each request has its own context."""
    protect(request.app.state.settings.data_dir, any_user_folder=True)


async def keep_athena_files_private_for_users(request: Request, user: Authed) -> None:
    """Same for signed-in routes: plain users get it, admins keep full access."""
    if not user.user.is_admin:
        protect(request.app.state.settings.data_dir, user.user.id)


LocationId = Annotated[int, Query(ge=1)]
RelPath = Annotated[str, Query(max_length=4096)]
UPLOAD_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_CHUNK = 64 * 1024 * 1024
PUBLIC_UPLOAD_MAX_FILE = 2 * 1024**3
PUBLIC_UPLOAD_RESERVE = 1024**3
# Shown in the browser instead of downloaded. No HTML, SVG or PDF: those can run script.
INLINE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
}
# Downloads are host files, so the browser must never run them as part of the app.
SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; media-src 'self'; sandbox",
}


Paths = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=4096)]], Field(min_length=1, max_length=1000)
]


class LocationOut(BaseModel):
    id: int
    name: str
    path: str
    available: bool
    """The folder exists."""
    writable: bool
    users_can_open: bool = False
    owner_id: int | None = None
    """Set on a user's own "My files" folder (shown to them as "My files")."""


class LocationIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=64)]
    path: Annotated[str, Field(min_length=1, max_length=1024)]
    users_can_open: bool = False
    """Let plain users open this location (admins always can)."""


class TextIn(BaseModel):
    location: int
    path: Annotated[str, Field(min_length=1, max_length=4096)]
    content: Annotated[str, Field(max_length=ops.MAX_TEXT)]
    version: str | None = None
    """From the read; the save fails if the file changed since."""


class NewFolderIn(BaseModel):
    location: int
    path: Annotated[str, Field(max_length=4096)] = ""
    """The folder to create it in."""
    name: str


class RenameIn(BaseModel):
    location: int
    path: Annotated[str, Field(min_length=1, max_length=4096)]
    name: str


class DeleteIn(BaseModel):
    location: int
    paths: Paths
    permanent: bool = False
    """Delete instead of moving to the trash."""


class ItemError(BaseModel):
    path: str
    error: str


class DeleteOut(BaseModel):
    deleted: list[str]
    errors: list[ItemError]


class TransferIn(BaseModel):
    op: Literal["copy", "move"]
    location: int
    paths: Paths
    dest_location: int
    dest_path: Annotated[str, Field(max_length=4096)] = ""
    on_conflict: OnConflict = "rename"
    """When the name is taken: add " (1)", skip the item, or replace a file."""


class UploadOut(BaseModel):
    received: int
    """Bytes stored so far; the next chunk starts here."""
    entry: FileEntry | None = None
    """The finished file, after the last chunk."""


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, FileError):
        return HTTPException(exc.status, exc.message)
    if isinstance(exc, PermissionError):
        where = f": {exc.filename}" if exc.filename else ""
        return HTTPException(status.HTTP_403_FORBIDDEN, f"No permission{where}")
    if isinstance(exc, OSError):
        return HTTPException(status.HTTP_400_BAD_REQUEST, exc.strerror or str(exc))
    raise exc


async def _run[T](fn: Callable[[], T]) -> T:
    """Run blocking file work in a thread and turn its errors into HTTP answers."""
    try:
        return await asyncio.to_thread(fn)
    except (FileError, OSError) as exc:
        raise _fail(exc) from exc


def _location(
    db: DbSession, location_id: int, user: User | None = None
) -> tuple[FileLocation, Path]:
    """The location and its folder. With `user`, a location they can't open is a 404."""
    try:
        loc = locations.get(db, location_id, user)
        return loc, root_of(loc.path)
    except FileError as exc:
        raise _fail(exc) from exc


def _check[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except (FileError, OSError) as exc:
        raise _fail(exc) from exc


def _location_out(loc: FileLocation) -> LocationOut:
    assert loc.id is not None
    path = Path(loc.path)
    return LocationOut(
        id=loc.id,
        name=loc.name,
        path=loc.path,
        available=path.is_dir(),
        writable=path.is_dir() and os.access(path, os.W_OK),
        users_can_open=loc.users_can_open,
        owner_id=loc.owner_id,
    )


def _access(loc: FileLocation) -> str:
    return f"{loc.path} (users {'can' if loc.users_can_open else 'cannot'} open it)"


def _refuse_users_folder(loc: FileLocation) -> None:
    if loc.owner_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That is a user's own folder; it goes with the account"
        )


def _target(loc: FileLocation, rel: str) -> str:
    return f"{loc.name}:/{rel.strip('/')}"


def _disposition(kind: str, name: str) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "_").replace("?", "_")
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


# --- Locations -------------------------------------------------------------------------


@router.get("/locations", operation_id="listFileLocations")
def list_locations(request: Request, db: DbSession, user: Authed) -> list[LocationOut]:
    """What the caller can open: everyone gets their own folder (made on first need);
    an admin opens every location, a user those an admin opened to users."""
    from athena.cloud.mounts import hidden_location_ids

    locations.ensure_user_folder(db, request.app.state.settings.data_dir, user.user)
    hidden = hidden_location_ids(db)
    return [
        _location_out(loc) for loc in locations.visible_to(db, user.user) if loc.id not in hidden
    ]


@router.post(
    "/locations",
    operation_id="addFileLocation",
    dependencies=[require_admin],
    status_code=status.HTTP_201_CREATED,
)
def add_location(body: LocationIn, user: Authed, db: DbSession) -> LocationOut:
    loc = _check(
        lambda: locations.save(
            db, FileLocation(name="", path=""), body.name, body.path, body.users_can_open
        )
    )
    audit.record(db, user.user.username, "files.location.add", loc.name, _access(loc))
    return _location_out(loc)


@router.put(
    "/locations/{location_id}", operation_id="updateFileLocation", dependencies=[require_admin]
)
def update_location(location_id: int, body: LocationIn, user: Authed, db: DbSession) -> LocationOut:
    loc = _check(lambda: locations.get(db, location_id))
    _refuse_users_folder(loc)
    loc = _check(lambda: locations.save(db, loc, body.name, body.path, body.users_can_open))
    audit.record(db, user.user.username, "files.location.edit", loc.name, _access(loc))
    return _location_out(loc)


@router.delete(
    "/locations/{location_id}",
    operation_id="removeFileLocation",
    dependencies=[require_admin],
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_location(location_id: int, user: Authed, db: DbSession) -> Response:
    """Only Athena forgets the location; the folder and its files stay."""
    loc = _check(lambda: locations.get(db, location_id))
    _refuse_users_folder(loc)
    db.delete(loc)
    db.commit()
    audit.record(db, user.user.username, "files.location.remove", loc.name, loc.path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Reading ---------------------------------------------------------------------------


@router.get("/list", operation_id="listFiles")
async def list_files(
    location: LocationId, db: DbSession, user: Authed, path: RelPath = ""
) -> Listing:
    _, root = _location(db, location, user.user)
    return await _run(lambda: ops.list_dir(root, resolve(root, path)))


@router.get("/text", operation_id="readTextFile")
async def read_text(location: LocationId, path: RelPath, db: DbSession, user: Authed) -> TextFile:
    _, root = _location(db, location, user.user)
    return await _run(lambda: ops.read_text(root, resolve(root, path)))


@router.get(
    "/download",
    operation_id="downloadFile",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}, "application/zip": {}}}},
)
async def download(
    location: LocationId, db: DbSession, user: Authed, path: RelPath = "", inline: bool = False
) -> Response:
    """A file, or a folder as a zip. With `inline`, images, audio and video are shown in
    the browser; everything else is always an attachment."""
    loc, root = _location(db, location, user.user)
    target = _check(lambda: resolve(root, path))
    return file_response(root, target, loc.name, inline)


def file_response(root: Path, target: Path, root_name: str, inline: bool) -> Response:
    """`target` as a download: a file, or a folder as a streamed zip (named `root_name`
    when it's `root` itself). Shared with the public share links."""
    if target.is_dir():
        base = target.name if target != root else root_name
        return StreamingResponse(
            ops.zip_folder(root, target, base),
            media_type="application/zip",
            headers={
                "Content-Disposition": _disposition("attachment", f"{base}.zip"),
                **SAFE_HEADERS,
            },
        )
    if not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That file doesn't exist")
    media = INLINE_TYPES.get(target.suffix.lower())
    show = inline and media is not None
    return FileResponse(
        target,
        media_type=media if show else "application/octet-stream",
        headers={
            "Content-Disposition": _disposition("inline" if show else "attachment", target.name),
            **SAFE_HEADERS,
        },
    )


# --- Changing --------------------------------------------------------------------------


@router.put("/text", operation_id="writeTextFile")
async def write_text(body: TextIn, db: DbSession, user: Authed) -> TextFile:
    _, root = _location(db, body.location, user.user)
    return await _run(
        lambda: ops.write_text(root, resolve(root, body.path), body.content, body.version)
    )


@router.post("/folder", operation_id="createFolder", status_code=status.HTTP_201_CREATED)
async def create_folder(body: NewFolderIn, db: DbSession, user: Authed) -> FileEntry:
    _, root = _location(db, body.location, user.user)

    def work() -> FileEntry:
        name = check_new_name(body.name)
        return ops.make_dir(root, resolve(root, body.path) / name)

    return await _run(work)


@router.post("/rename", operation_id="renameFile")
async def rename(body: RenameIn, db: DbSession, user: Authed) -> FileEntry:
    _, root = _location(db, body.location, user.user)

    def work() -> FileEntry:
        name = check_new_name(body.name)
        return ops.rename(root, existing_entry(root, body.path), name)

    return await _run(work)


@router.post("/delete", operation_id="deleteFiles")
async def delete(body: DeleteIn, user: Authed, db: DbSession) -> DeleteOut:
    """Moves to the trash unless `permanent`. Each path succeeds or fails on its own."""
    loc, root = _location(db, body.location, user.user)
    deleted: list[str] = []
    errors: list[ItemError] = []
    for rel in body.paths:
        try:
            await asyncio.to_thread(
                lambda rel=rel: ops.delete(existing_entry(root, rel), body.permanent)
            )
            deleted.append(rel)
        except (FileError, OSError) as exc:
            errors.append(ItemError(path=rel, error=_fail(exc).detail))
    if deleted:
        how = "permanently" if body.permanent else "to trash"
        more = f" and {len(deleted) - 20} more" if len(deleted) > 20 else ""
        shown = ", ".join(deleted[:20]) + more
        audit.record(db, user.user.username, "file.delete", _target(loc, ""), f"{how}: {shown}")
    return DeleteOut(deleted=deleted, errors=errors)


@router.post("/transfer", operation_id="transferFiles", status_code=status.HTTP_202_ACCEPTED)
async def transfer(body: TransferIn, request: Request, user: Authed, db: DbSession) -> JobOut:
    """Copy or move items, possibly to another location, as a job."""
    loc, root = _location(db, body.location, user.user)
    dest_loc, dest_root = _location(db, body.dest_location, user.user)

    def check() -> tuple[list[tuple[str, Path]], Path]:
        dest = resolve(dest_root, body.dest_path)
        if not dest.is_dir():
            raise BadPath("The destination isn't a folder")
        return [(rel, existing_entry(root, rel)) for rel in body.paths], dest

    sources, dest = await _run(check)
    verb = "Copy" if body.op == "copy" else "Move"
    count = f"{len(sources)} items" if len(sources) > 1 else sources[0][1].name
    where = _target(dest_loc, body.dest_path)

    async def work(job: Job) -> None:
        failed = 0
        for rel, src in sources:
            try:
                placed = await asyncio.to_thread(ops.transfer, body.op, src, dest, body.on_conflict)
            except (FileError, OSError) as exc:
                failed += 1
                await job.log(f"{rel}: {_fail(exc).detail}")
                continue
            if placed is None:
                await job.log(f"{rel}: skipped, {src.name} is already there")
            else:
                await job.log(f"{rel} → {placed.name}")
        if failed:
            raise RuntimeError(f"{failed} of {len(sources)} items failed")

    if body.op == "move":
        audit.record(
            db,
            user.user.username,
            "file.move",
            _target(loc, ""),
            f"{', '.join(r for r, _ in sources[:20])} → {where}",
        )
    jobs: JobManager = request.app.state.jobs
    return jobs.start(
        f"{verb} {count} to {where}", work, user_visible=True, owner_id=user.user.id
    ).out()


# --- Uploads ---------------------------------------------------------------------------


@router.post(
    "/upload",
    operation_id="uploadChunk",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_chunk(
    request: Request,
    location: LocationId,
    db: DbSession,
    user: Authed,
    name: Annotated[str, Query(min_length=1, max_length=255)],
    upload_id: Annotated[str, Query(pattern=UPLOAD_ID.pattern)],
    offset: Annotated[int, Query(ge=0)],
    total: Annotated[int, Query(ge=0)],
    path: RelPath = "",
    overwrite: bool = False,
) -> UploadOut:
    """One piece of a file, sent as the raw request body. Send the pieces in order with
    their `offset`; the file appears under its name after the last one. A piece at
    offset 0 starts over."""
    _, root = _location(db, location, user.user)
    folder = _check(lambda: resolve(root, path))
    return await receive_chunk(
        request, root, folder, name, upload_id, offset, total, "overwrite" if overwrite else "fail"
    )


async def receive_chunk(
    request: Request,
    root: Path,
    folder: Path,
    name: str,
    upload_id: str,
    offset: int,
    total: int,
    on_conflict: Literal["fail", "overwrite", "rename"],
    public: bool = False,
) -> UploadOut:
    """Store one piece of an upload into `folder`. With "rename", a taken name gets
    " (1)" added when the file is finished. Shared with the public share links, which
    (`public`) take at most PUBLIC_UPLOAD_MAX_FILE per file and never fill the disk past
    PUBLIC_UPLOAD_RESERVE: anyone with the link can upload."""

    def prepare() -> tuple[Path, Path]:
        if not folder.is_dir():
            raise BadPath("The folder to upload to doesn't exist")
        target = folder / check_new_name(name)
        part = ops.upload_part(folder, upload_id)
        if offset == 0:
            ops.clear_stale_uploads(folder)
            if target.exists(follow_symlinks=False) and on_conflict == "fail":
                raise Conflict(f"{name} already exists")
            part.unlink(missing_ok=True)
        size = part.stat().st_size if part.exists() else 0
        if size != offset:
            raise Conflict(f"Expected the piece at byte {size}")
        if public and total > PUBLIC_UPLOAD_MAX_FILE:
            raise FileError("That file is too large for an upload link")
        reserve = PUBLIC_UPLOAD_RESERVE if public else 0
        if shutil.disk_usage(folder).free - reserve < total - size:
            raise FileError("There isn't enough free space for this file")
        return part, target

    part, target = await _run(prepare)
    received = offset
    buffer = bytearray()
    try:
        with part.open("ab") as f:
            async for data in request.stream():
                received += len(data)
                if received > total or received - offset > MAX_CHUNK:
                    raise BadPath("The piece is larger than announced")
                buffer += data
                if len(buffer) >= ops.CHUNK:
                    await asyncio.to_thread(f.write, bytes(buffer))
                    buffer.clear()
            if buffer:
                await asyncio.to_thread(f.write, bytes(buffer))
    except (FileError, OSError) as exc:
        part.unlink(missing_ok=True)
        raise _fail(exc) from exc
    if received < total:
        return UploadOut(received=received)

    def finish() -> Path:
        placed = target
        if on_conflict == "rename":
            placed = folder / available_name(folder, target.name)
        ops.finish_upload(part, placed, on_conflict == "overwrite")
        return placed

    placed = await _run(finish)
    return UploadOut(received=received, entry=ops.describe(root, placed))


@router.delete("/upload", operation_id="cancelUpload", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_upload(
    location: LocationId,
    db: DbSession,
    user: Authed,
    upload_id: Annotated[str, Query(pattern=UPLOAD_ID.pattern)],
    path: RelPath = "",
) -> Response:
    _, root = _location(db, location, user.user)
    await _run(lambda: ops.upload_part(resolve(root, path), upload_id).unlink(missing_ok=True))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
