# Spec: Terminal multi-session and saved sessions

**Status:** Draft · **Milestone:** M5 follow-up (terminal) · **Design:** `docs/design/terminal.md`

## Goal

Let an admin keep several terminals open at once (tabs in the `/terminal` page and several container shells) and come back to a terminal session after closing the browser or navigating away — output that happened while away is replayed, and a session can be killed explicitly. Today the UI replaces the single terminal on "New session", closing it, and every disconnect kills the pty.

Who it's for: admins using Athena as a daily shell (long-running tasks, logs, monitoring) who don't want to lose output when they close a tab.

## Non-goals

- Sharing a terminal between users, or attaching to a session started outside Athena (no `tmux`/`screen` integration).
- Recording sessions to a file or replaying them as video.
- Surviving an Athena restart or a server crash: sessions live in the server process; a restart kills them (the pty can't be reattached across processes). The UI shows them as "lost".
- Persisting across devices beyond replaying server-side scrollback while the session is alive.
- Raising the global limit beyond the existing 10 without a settings change (out of scope; keep `MAX_SESSIONS`).

## Platforms

No new capability. Uses the existing `terminal.host` and `containers` capabilities. Works on Linux, macOS, Windows exactly as today; the pty backend is unchanged. The only change is that the server keeps a session (and its scrollback) alive independent of any WebSocket, and the UI lists/reattaches to sessions.

## Design

### Server

- **Session identity and lifecycle.** A terminal session becomes a first-class object with an id (`ts_<uuid>`), independent of the WebSocket that created it. `terminal_sessions` (app state) changes from `dict[pid, Event]` to a registry of `TerminalSession` objects keyed by id, each holding its `PtySession`, a bounded scrollback buffer, the target, the owning username, start time, and a set of attached WebSocket ids. The WebSocket is now an *attachment* to a session, not the session itself.
- **Create.** `POST /api/terminal/sessions` (admin, terminal enabled, capability ready) with `{target, cols, rows}` starts a pty and returns `{id, target, created_at}`. Audit `terminal.open` here. Enforces `MAX_SESSIONS`.
- **List.** `GET /api/terminal/sessions` returns the caller's own sessions with `{id, target, created_at, alive, attached}`.
- **Attach.** `WS /api/terminal/ws?session=<id>` (replaces `?target=`; keep `?target=` as a deprecated shortcut that creates+attaches in one step for one release). Auth/CSRF/admin/capability checks as today. On attach, replay the scrollback buffer as binary frames before live output, then live frames. Input/resize as today.
- **Kill.** `DELETE /api/terminal/sessions/{id}` (admin/owner) kills the pty and removes it; audit `terminal.close` with reason "killed by user" and duration. `close_all()` (terminal turned off) iterates and kills all.
- **Scrollback.** A bounded ring buffer per session, e.g. 256 KiB (`SCROLLBACK_BYTES`), appended on every pty chunk, dropping oldest bytes when full. Not persisted to disk (sessions don't survive restart).
- **Expiry.** A session with no attached WebSocket for `IDLE_TIMEOUT` (default 30 min, constant in v1) is killed automatically, audit reason "idle timeout". A session whose pty exits keeps its scrollback for `EXITED_RETAIN` (default 5 min) so the user can read the tail, then is removed.
- **Signed-out / expired session.** Keep current behavior (kill on sign-out) for v1; the idle timeout covers the "closed laptop" case.
- **Multiple attachments.** Allow more than one WebSocket attached to the same session (view from two tabs) with output fanned out; input from any. Broadcast chunks to all attached sockets.
- **Concurrency limits.** `MAX_SESSIONS` counts sessions, not attachments.

### Web

- `/terminal` page becomes a tabbed view: a list of sessions (tabs) with target + status, "New session" button (opens a small dialog for target: host or pick a running container), close (×) per tab, and the active session's `<Terminal>` instance. Switching tabs remounts xterm and relies on server replay.
- Container Shell sheet (`shell-sheet.tsx`): closing the sheet detaches; the session stays alive and appears in the `/terminal` list. User can kill it from `/terminal`.
- `terminal-session.tsx` gains an `attached`/`replaying` phase; `target` becomes optional (session id mode).
- Capability gating unchanged.

### Assistant / MCP

None in v1.

### Security

Admin only, as today. Sessions owned by the creating user; non-owner admin can list/kill for cleanup. Audit every create/kill with username and target. CSRF on WebSocket attach as today. Scrollback may contain secrets typed in the terminal; in-memory only, never logged, never returned via REST except to the owner over the authenticated WebSocket.

### Dependencies

None new.

## Parts

1. **Server session registry + REST** (`feat(terminal): session objects with create/list/kill`) — refactor `terminal_sessions` to a registry, add create/list/kill endpoints, keep `?target=` shortcut. Tests: create/list/kill, max sessions, owner scoping. No UI change yet.
2. **Attach + scrollback + idle expiry** (`feat(terminal): attach to a session, replay scrollback`) — `WS ?session=`, ring buffer, replay, exited-retain, idle timeout. Tests: attach replay, second attachment, kill via DELETE, idle expiry. Keep `?target=` working.
3. **Multi-tab UI** (`feat(web): terminal tabs for multiple sessions`) — `/terminal` tabs, new-session dialog, per-tab close, container shells detach instead of kill. Browser-verified.
4. **Exited-session retention + "lost on restart" messaging** (`feat(web): show exited/lost terminal sessions`) — small.

## Acceptance checks

- Server: `test_terminal.py` extended — create two sessions, attach both, output to one doesn't appear in the other; scrollback replay contains prior output; DELETE kills and subsequent attach gets 404/410; max sessions returns 4429; idle timeout kills after mocked clock (or shorter constant in tests).
- Browser (`athena-ui-verify`): open two terminals, run a long command in one, switch tabs, output continues; close tab, session persists in list, reattach replays; kill session; restart server → sessions show "lost".
- Real host: not required (pty backend unchanged).

## Open questions

- **Signed-out behavior** — kill the pty on sign-out (current behavior, simpler, no orphaned shells) or keep it for re-login (more useful, but leaves processes running after logout)? Recommendation: keep current behavior (kill on sign-out) for v1; the idle timeout covers the "closed laptop" case without needing re-login. Revisit if users ask.
- **Tab switching: keep xterm mounted or remount + replay?** Recommendation: remount + server replay. Simpler, and server scrollback is the source of truth; avoids N xterm instances eating memory. Downside: client-side scroll position resets; acceptable.
- **Container shells: detach on sheet close or kill?** Recommendation: detach on close, session stays alive and shows in `/terminal`. Matches "saved sessions" goal; user can kill from `/terminal`. Risk: forgotten shells accumulate until idle timeout — mitigated by the 30-min idle kill.
- **Idle timeout value and whether it's a setting.** Recommendation: constant 30 min in v1; add to Settings → System only if asked.
- **Should exited sessions' scrollback be downloadable?** Recommendation: no; just viewable.
- **Back-compat of `?target=`.** Recommendation: keep for one release as create+attach, then remove. Needed so old bookmarks/links don't break.
