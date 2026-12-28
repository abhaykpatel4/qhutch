# QHutch: build brief

A local SQL workbench for Trino, meant to be public on GitHub. A Python server runs on the user's computer (Windows, Mac or Linux); the browser shows the UI.
Personal and company details belong in `CLAUDE.local.md` in the parent folder, outside this repository, never here.

## Status

Checked on Windows in December 2026 against the mocks in `tests/`.

| Part | File | State |
| --- | --- | --- |
| Trino client, runs, column summary | `studio/trino.py` | Passes tests against the mock, including the browser sign-in exchange. A rejected login is not retried until Save and connect, so lookups can't lock the account. |
| Settings, history, saved queries, encrypted secrets | `studio/store.py` | Passes tests. Windows password encryption (DPAPI) works. |
| Download: CSV, TSV, Excel, JSON lines, Parquet | `studio/export.py` | CSV and Excel tested through the API. Parquet read back with Arrow, DuckDB and Polars. |
| HTTP server and API | `studio/server.py` | Main routes tested. |
| SQL formatter in house style | `studio/formatter.py` | Works from the Format button. Returns the original if anything but spacing or case would change. |
| Adding queries to a Trino table | `studio/table.py`, `web/table.js` | Set up once, then one click. Tested against a stand-in Trino, not yet on a real server. |
| Suggestions from past SQL | `studio/suggest.py` | Joins and next lines work in the editor. Tried on the real query sheet: about 2,600 statements indexed in 2 s. |
| Google Sheets and file import | `studio/sheets.py` | Google sign-in and live sync work on a real sheet. |
| Results into a new Google Sheet | `studio/gsheet.py`, `resultToSheet` in `web/push.js` | Tested against a sheet in memory, not yet on a real account. |
| Adding queries to a sheet | `studio/push.py`, `web/push.js` | Set up once, then one click. Columns are matched by name. Tested against a sheet in memory. |
| Access from other devices | `studio/lan.py`, `Remote` in `studio/server.py` | Tested, including on real network addresses at GitHub. |
| Start at sign-in, stop | `studio/startup.py` | Run key, LaunchAgent or autostart file; off by default. Tested from source and packaged. |
| Mac: Keychain and menu bar icon | `studio/keychain.py`, `studio/tray_mac.py` | Through ctypes. Can only be tested on a Mac (`tests/test_mac.py`, run by GitHub). The menu needs the main thread, so the server runs in another one. |
| Icon by the clock, Start menu and desktop icons | `studio/tray.py`, `studio/shortcuts.py` | Windows only, through ctypes. Tested from source and as the .exe. |
| System differences | `studio/system.py` | Certificates and library paths. |
| Packaged apps and release | `packaging/`, `.github/workflows/` | Every push builds and tests Windows, Mac (both chips) and Linux. A `v*` tag publishes them; the M-series file joins later when GitHub has a machine. Without a console, output goes to `app.log` in the data folder. |
| Website | `docs/` | One page, published by GitHub Pages from `main`. Describe only what the latest release can do, since its links download that. Pictures use made-up data. |
| Name, tagline, version | `web/brand.json`, `studio/brand.py` | One place to rename the app. |
| Claude panel backend | `studio/claude.py` | Starts Claude Code; no answer seen yet because its sign-in had expired. |
| Other AIs in the panel | `studio/ai.py` | Claude API and OpenAI's chat format, with keys, or OpenRouter sign-in. Tested against a stand-in; no real account tried yet. |
| Tools for Claude Desktop (MCP) | `studio/bridge.py` | Propose, approve and reject tried in the page. |
| Start-up, tabs, editor, running, events | `web/app.js` | Works in the browser. |
| Shared state and shortcut list | `web/state.js` | |
| Results panel and virtual grid | `web/results.js`, `web/grid.js` | Works with 200,000 rows and 120 columns. Copying from the grid is untested. |
| Mistakes while typing | `web/lint.js`, `web/lex.js` | Definite mistakes only, from the text alone. Must stay silent on correct SQL: add every false alarm to `tests/test_lint.mjs`. |
| Pivot and charts | `studio/pivot.py`, `web/pivot.js`, `web/chart.js` | Sums are exact and done on the server. Charts are plain SVG: one axis, at most 8 series in a fixed colour order checked for colour blindness, a table next to every chart. |
| Tables, history, saved, query base | `web/side.js` | Works in the browser. |
| Settings, Claude panel and diff | `web/settings.js`, `web/claude.js` | Work in the browser, apart from a real Claude answer. |
| Trino language: colours, completion, ghost text | `web/sql.js` | Colours and completion work in the browser. Ghost text checked only through the API. |

## Do next

1. Phase 1 gate: sign in to the real server and check that results match another Trino client for the same query.
2. Phase 2 gate: columns appear after a table alias on the real server, without slowing the editor.
3. Phase 3: sync the query sheet, or import it as Excel, and check its usual joins are suggested. Still to build: query parameters (`{{start_date}}`).
4. Phase 4 gate: with Claude Code signed in, fix a failed query and rerun it without leaving the app.
5. Phase 5: done.

## Learned while building

- Trino offers both sign-ins: a 401 carries `Basic` and a `Bearer` challenge with `x_token_server`. So `password` and `browser` are both offered in Settings.
- Never dispose a Monaco diff editor. It breaks tooltips shared with the main editor and leaves the suggestion list blank. `claude.js` keeps one and reuses it.
- Apply a dialog's result on the click, not in its `close` event, which can arrive late.

## Rules

- Nothing personal in the project: no company addresses, sheet links, client IDs, emails or real table names, also not as defaults, placeholders or test data. Run `python tests/test_private.py` before every push.
- Sheets: ask Google for read access only, and for edit access when the user first adds a query. Insert rows, never overwrite. A result only ever goes into a sheet the app has just made (`studio/gsheet.py`). Writes use a fresh connection, so a retry can't add a row twice.
- Never write a password, token or user ID into code, logs, tests or this file. Secrets go through `Store.secret_set`.
- The main server listens on 127.0.0.1 only. Keep the host check and the `X-Studio-Token` check.
- Access from other devices (`studio/lan.py`) is off by default, private addresses only, behind the access code. Other devices may use only the calls in `ALLOWED`; a new API call is closed to them unless added there. Never give them connections, secrets, paths, Claude, network or start-up settings. Run `python tests/test_lan.py` after any change to the server.
- The Google Sheet and the Trino table are archives: add rows only, on the user's click, never update or delete. Create a table only after the user has seen the statement.
- Never send a statement twice by itself (`Http.request` in `studio/trino.py`): a query over a kept connection is repeated only when it can't have reached the server. `tests/test_connection.py` covers it.
- No AI ever runs a query without approval in the app, and every edit is a diff.
- Keys for other AIs go through `Store.secret_set` and only to the address they were saved for. Result rows are off for each of them until the user switches them on. Don't use the sign-in of another vendor's program (Google forbids it for Gemini CLI).
- Claude never runs a query without approval in the app. `claudeReadsRows` is on by default (first 50 rows) and must have a visible switch.
- Claude uses the installed Claude Code login by default; an API key is a separate choice.
- Python standard library only. Parquet is written by `studio/parquet.py`.
- The server keeps the page's files from its start (`Web` in `server.py`), so an update can't mix old and new. Use `QHUTCH_DEV=1` while editing `web/`. `web/sw.js` only shows `web/offline.html` when the server is not running.
- Send integers above 2^53 to the page as text (`js_safe`), or transaction IDs lose digits.
- House SQL style is `HOUSE_STYLE` in `studio/store.py`.

## Commands

- Start: the `Start QHutch on …` file for the system, or `python app.py`
- Test: `python tests/test_smoke.py`, `python tests/test_connection.py`, `python tests/test_push.py`, `python tests/test_ai.py`, `node tests/test_lint.mjs`, `python tests/test_startup.py`, `python tests/test_tray.py`, `python tests/test_lan.py`, `python tests/test_parquet.py`, `python tests/test_pivot.py`, `python tests/test_private.py`
- Build the app: `packaging\build.bat`, or `packaging/build.sh` on Mac and Linux
- User data: `~/.qhutch`, or `~/.trino-studio` for anyone who used the app under its first name
