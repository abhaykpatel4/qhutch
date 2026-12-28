<p><img src="web/icon.svg" alt="" width="72" height="72"></p>

# QHutch

A local SQL workbench for [Trino](https://trino.io). It runs on your own computer and opens in your browser. There is no server to set up and no account.

**[Website](https://abhaykpatel4.github.io/qhutch/)** · **[Download](../../releases/latest)**

![QHutch with a Trino query, its result rows, the tables on the left and a second query running in another tab](docs/img/workbench.jpg)

| Pivot tables and charts | Suggestions, in the dark theme |
| --- | --- |
| ![Line chart of monthly order amounts for seven cities](docs/img/chart.jpg) | ![Date functions suggested while typing, with the results to the right of the query](docs/img/dark.jpg) |

The data in the pictures is made up.

## What it does

- **Tabs that run side by side**, and reopen after a restart.
- **Live progress**: percentage, splits, rows and data read, CPU and memory. **Kill query** ends the query on the cluster, not only in the app.
- **Results** you can sort, search, summarise and download as CSV, Excel, a zipped CSV, Parquet or JSON lines, copy with one click, or open in a new Google Sheet. Long IDs keep every digit. Show them below the query or to its right.
- **Pivot tables and charts** of the rows you fetched, in a window of their own. Save them as CSV or PNG.
- **Suggestions** for tables, columns and functions, plus the joins and filters you have used before. They are worked out on your computer, without AI.
- **Mistakes underlined while you type**, such as a missing bracket, a stray comma or a misspelt keyword. Can be switched off.
- **Six themes**: light, warm paper, dark, dark green, high-contrast black, or the same as your system.
- **Safety checks** before DROP or DELETE, and when a partition filter is missing.
- **Saved queries by project**, which you can also add to a Google Sheet in the layout it already has.
- **AI panel** (optional) that explains, fixes and rewrites the open query, with Claude, GPT, Gemini, a model on your own computer and others. Every change is a diff you accept or reject, and no query runs without your approval.

## Start

Download the file for your computer from [Releases](../../releases/latest). There is nothing else to install.

| Your computer | File | First start |
| --- | --- | --- |
| Windows | `QHutch-Windows.exe` | Double-click it. If Windows warns you, choose **More info**, then **Run anyway**. |
| Mac, M-series chip | `QHutch-Mac-M-series.zip` | Unzip, move QHutch to **Applications**, open it and press **Done** on the warning. Then press **Open Anyway** in **System Settings, Privacy & Security**. |
| Mac, Intel chip | `QHutch-Mac-Intel.zip` | The same |
| Linux, x86-64 | `QHutch-Linux.tar.gz` | Unpack it, then run `./QHutch`. Needs glibc 2.35 or newer. |

Not sure which Mac you have? Open the Apple menu, **About This Mac**: "Chip" means M-series, "Processor" means Intel.

The warnings appear because the apps aren't signed. The Mac app has no Dock icon; its icon is in the menu bar at the top of the screen, with the network address and Quit. Open the app again to bring the page back.

Security software may block new unsigned apps, above all when you switch on starting at sign-in.

**From source, with Python 3.9 or newer:** open the file for your system.

| Your computer | File |
| --- | --- |
| Windows | Double-click `Start QHutch on Windows.bat` |
| Mac | Double-click `Start QHutch on Mac.command`. The first time, macOS may ask you to allow it in **System Settings, Privacy & Security**. |
| Linux | Run `Start QHutch on Linux.sh` |

Then add your Trino address under **Settings, Connections**. Sign in with a user ID and password, a token, or your company sign-in if your Trino server offers it.

### Start by itself

Switch on **Settings, Start and stop, Start QHutch when I sign in to this computer**. It then runs in the background, ready at `http://127.0.0.1:8765`. It is off unless you switch it on. Put the app where it will stay first; if you move it later, switch the option on again.

On Windows, the same page adds QHutch to the Start menu or the desktop. While the app runs, its icon is by the clock, perhaps behind the small arrow. Click it to open the page. Right-click it for the network address, the access code and **Quit QHutch**.

Closing the browser tab doesn't stop the app. Use **Stop QHutch** on the same page.

## Connect an AI (optional)

The side panel can explain, fix and rewrite the open query. Choose the AI under **Settings, AI & MCP**, and switch between connected ones at the top of the panel.

| AI | How to connect |
| --- | --- |
| Claude, with your Claude plan | Sign in through [Claude Code](https://code.claude.com/docs). No API key. |
| Claude, with an API key | Paste a key |
| OpenRouter: models from OpenAI, Google, Anthropic and others | Sign in with your browser, or paste a key |
| OpenAI, Google Gemini, Groq, Mistral, DeepSeek | Paste a key |
| Ollama, LM Studio | Nothing to enter. They run on your own computer. |
| A company AI gateway, Azure OpenAI, vLLM | Enter the address, and a key if it needs one |

- Every change is a diff you accept or reject, and no query runs without your approval, whichever AI you use.
- Your question, the open SQL, table and column names, errors and past queries it looks up go to the AI you chose. Result rows (the first 50) go to Claude Code unless you switch that off, and to the others only if you switch it on.
- Claude Desktop and other apps that support MCP can also work with your open tabs. See **Connect AI apps (MCP)** on the same page.

## Connect Google Sheets (optional)

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and turn on the **Google Sheets API**.
2. Create an OAuth client of type **Desktop app**.
3. Enter its client ID and secret under **Settings, My queries**, and sign in. The same sign-in serves both reading sheets and adding to one.

The app asks to read sheets only. It asks for permission to edit the first time you add a query to a sheet or open a result in one. Adding a query always inserts a new row and never overwrites cells.

**Open in Google Sheets**, in the download menu, puts a result into a new sheet and leaves your other sheets alone. The rows are uploaded to your Google Drive, up to 10 million cells. Without a Google sign-in, it can copy the rows and open an empty sheet to paste them into.

## Save queries to your own archive (optional)

Saved queries can go to a Google Sheet, to a Trino table, or to both. Set each up once under **Settings, My queries**. The archive is yours: changing or deleting a query in the app never touches it.

### A Trino table

Enter a catalog, a schema you can write to, and a table. If the table doesn't exist, the app shows the `CREATE TABLE` statement and creates it only when you agree. Then choose what goes into each column.

After that, **Add to table** next to a saved query adds one row. **Add all saved queries** on the settings page adds them in a single statement, which suits Hive better than many small ones. If the connection breaks while adding, the app never sends the row again by itself; it tells you to look in the table first.

### A Google Sheet

Choose a sheet, a tab and what goes into each column: today's date, the query's name, project, who asked for it, notes, or a fixed text. You do this once. After that, **Add to sheet** next to a saved query adds it as a new row with one click. If the sheet's columns are renamed later, the app asks you to check the setup again instead of guessing.

Where the row goes depends on the tab's first row, which must have a `Query` or `SQL` column:

| Your tab has | Where the query goes |
| --- | --- |
| An empty first header, with project names alone in column A | At the end of that project's block |
| A `Project` column | At the end, with the project filled in |
| Neither | At the end |

## Use it from other devices (optional)

**Settings, Network** lets other devices on the same private network open the app at an address such as `192.168.x.x:8765`. It is off unless you switch it on.

- A device must enter the access code shown on that page. After 8 wrong codes, everyone waits a minute.
- It can run queries **with your Trino sign-in** and see your history, saved queries and results. It can't see or change connections, passwords, sign-ins or paths, and can't use the AI panel.
- The connection is **not encrypted**. Use it only on a network you trust.

## Your data

Connections, passwords, sheet links, history and saved queries are kept in `.qhutch` in your user folder, never in this folder. On Windows, passwords and tokens are encrypted for your Windows user. On a Mac they are encrypted with a key in your Keychain. On Linux they are only protected by file permissions. The app listens on `127.0.0.1` only, unless you switch on access from other devices.

## Develop

Python standard library and plain JavaScript, with no build step. The server reads the files in `web` once, when it starts; set `QHUTCH_DEV=1` to have changes show on reload.

```
python tests/test_smoke.py     # server, against a stand-in for Trino
python tests/test_connection.py # connections that died while idle
python tests/test_ai.py        # other AIs, against a stand-in
node tests/test_lint.mjs       # the mistake checker (needs Node)
python tests/test_push.py      # Google Sheets, against a sheet in memory
python tests/test_tray.py      # Windows: the icon by the clock, Start menu and desktop icons
python tests/test_lan.py       # access from other devices, and what must stay closed
python tests/test_parquet.py   # Parquet files, read back with other tools if installed
python tests/test_pivot.py     # pivot sums, checked against a plain calculation
python tests/test_startup.py   # start at sign-in, and stop
python tests/test_private.py   # fails if anything personal would be published
```

To build the app, install PyInstaller and run `packaging\build.bat`, or `packaging/build.sh` on Mac and Linux. To publish a version, change `VERSION` in `studio/brand.py`, then push a matching tag such as `v0.3.1`; GitHub tests, builds and releases it for all three systems.

To rename the app or point it at your own repository, edit `web/brand.json`, `web/icon.svg` and the files in `packaging`. The website is `docs`, published by GitHub Pages; change its address in `docs/index.html` and `docs/sitemap.xml` too.

## Credits

[Monaco editor](https://github.com/microsoft/monaco-editor) (MIT), Hanken Grotesk and JetBrains Mono (SIL Open Font License); their licences are in `web/vendor`. Trino is a trademark of the Trino Software Foundation. This project is independent and not endorsed by it.

## Licence

[MIT](LICENSE). The bundled editor and fonts keep their own licences, listed above.

## Contact

Report problems under [Issues](../../issues), or write to abhaykpatel3@gmail.com. Issues are public, so leave out company names, table names and data.
