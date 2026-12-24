<p><img src="web/icon.svg" alt="" width="72" height="72"></p>

# QHutch

A local SQL workbench for [Trino](https://trino.io). It runs on your own computer and opens in your browser. There is no server to set up and no account.

## What it does

- **Tabs that run side by side**, and reopen after a restart.
- **Live progress**: percentage, splits, rows and data read, CPU and memory. **Kill query** ends the query on the cluster, not only in the app.
- **Results** you can sort, search, summarise and download as CSV or Excel. Long IDs keep every digit.
- **Suggestions** for tables, columns and functions, plus the joins and filters you have used before. They are worked out on your computer, without AI.
- **Safety checks** before DROP or DELETE, and when a partition filter is missing.
- **Saved queries by project**, which you can also add to a Google Sheet in the layout it already has.
- **Claude panel** (optional) that explains, fixes and rewrites the open query. Every change is a diff you accept or reject, and Claude never runs a query without your approval.

## Start

Download the file for your computer from [Releases](../../releases/latest). There is nothing else to install.

| Your computer | File | First start |
| --- | --- | --- |
| Windows | `QHutch.exe` | Double-click it. If Windows warns you, choose **More info**, then **Run anyway**. |
| Mac, M-series chip | `QHutch-mac-apple-silicon.zip` | Unzip, move QHutch to **Applications**, open it and press **Done** on the warning. Then press **Open Anyway** in **System Settings, Privacy & Security**. |
| Mac, Intel chip | `QHutch-mac-intel.zip` | The same |
| Linux, x86-64 | `qhutch-linux-x86_64.tar.gz` | `tar -xzf` it, then run `./qhutch`. Needs glibc 2.35 or newer. |

The warnings appear because the apps aren't signed. The Mac app has no Dock icon; it lives in your browser. Open it again to bring the page back.

**From source, with Python 3.9 or newer:** on Windows double-click `start.bat`. On Mac or Linux run `python3 app.py`.

Then add your Trino address under **Settings, Connections**. Sign in with a user ID and password, a token, or your company sign-in if your Trino server offers it.

### Start by itself

Switch on **Settings, Start and stop, Start QHutch when I sign in to this computer**. It then runs in the background, ready at `http://127.0.0.1:8765`. It is off unless you switch it on. Put the app where it will stay first; if you move it later, switch the option on again.

Closing the browser tab doesn't stop the app. Use **Stop QHutch** on the same page.

## Connect Claude (optional)

The panel uses [Claude Code](https://code.claude.com/docs) and your own Claude plan, so it needs no API key. **Settings, Claude** has the steps and a button to test the connection. The first 50 result rows are sent with a question unless you switch that off.

## Connect Google Sheets (optional)

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and turn on the **Google Sheets API**.
2. Create an OAuth client of type **Desktop app**.
3. Enter its client ID and secret under **Settings, Query base**, and sign in.

The app asks to read sheets only. It asks for permission to edit the first time you add a query to a sheet. It always inserts new rows and never overwrites cells.

How a query is placed depends on the tab's first row, which must have a `Query` or `SQL` column:

| Your tab has | Where the query goes |
| --- | --- |
| An empty first header, with project names alone in column A | At the end of that project's block |
| A `Project` column | At the end, with the project filled in |
| Neither | At the end |

## Your data

Connections, passwords, sheet links, history and saved queries are kept in `.qhutch` in your user folder, never in this folder. On Windows, passwords and tokens are encrypted for your Windows user. On Mac and Linux they are only protected by file permissions. The app listens on `127.0.0.1` only.

## Develop

Python standard library and plain JavaScript, with no build step.

```
python tests/test_smoke.py     # server, against a stand-in for Trino
python tests/test_push.py      # Google Sheets, against a sheet in memory
python tests/test_startup.py   # start at sign-in, and stop
python tests/test_private.py   # fails if anything personal would be published
```

To build the app, install PyInstaller and run `packaging\build.bat`, or `packaging/build.sh` on Mac and Linux. To publish a version, change `VERSION` in `studio/brand.py`, then push a matching tag such as `v0.3.1`; GitHub tests, builds and releases it for all three systems.

To rename the app, edit `web/brand.json`, `web/icon.svg` and the files in `packaging`.

## Credits

[Monaco editor](https://github.com/microsoft/monaco-editor) (MIT), Hanken Grotesk and JetBrains Mono (SIL Open Font License); their licences are in `web/vendor`. Trino is a trademark of the Trino Software Foundation. This project is independent and not endorsed by it.

## Licence

[MIT](LICENSE). The bundled editor and fonts keep their own licences, listed above.
