A local SQL workbench for Trino. It runs on your own computer and opens in your browser. **New in 0.5.2:** results open in Google Sheets or sit beside the query, and copying is one click.

| Your computer | Download |
| --- | --- |
| Windows | `QHutch-Windows.exe` |
| Mac with an M-series chip | `QHutch-Mac-M-series.zip` |
| Mac with an Intel chip | `QHutch-Mac-Intel.zip` |
| Linux, 64-bit Intel or AMD | `QHutch-Linux.tar.gz` |

If the M-series file isn't in the list yet, it is waiting for GitHub to test it and will be added here. Until then the Intel version should also run on an M-series Mac, through Apple's Rosetta.

There is nothing else to install. The apps aren't signed, so Windows and Mac ask you to confirm the first time:

- **Windows:** double-click it. If "Windows protected your PC" appears, choose **More info**, then **Run anyway**.
- **Mac:** unzip it, move QHutch to **Applications** and open it. When macOS says it can't check the app, press **Done**, then go to **System Settings, Privacy & Security** and press **Open Anyway**.
- **Linux:** run `tar -xzf QHutch-Linux.tar.gz`, then `./QHutch`. Needs glibc 2.35 or newer, such as Ubuntu 22.04.

GitHub built these files from this source. `SHA256SUMS.txt` lets you check a download.

What changed since 0.4.6:

- **Open in Google Sheets**, in the download menu, puts a result into a new sheet and leaves your other sheets alone. Sign in with Google once under Settings, My queries
- **Results to the right of the query**, or below it as before (Alt+Shift+R)
- **Copy** button beside Stages: copies the rows with their headings, up to 10,000. Change the number in Settings, Editor
- **Copy header only**, in the right-click menu of the results: the column names with commas, ready for a SELECT
- **Alt+Shift+T** brings back the last closed tab, with its results
- Downloads can be zipped: **CSV (.zip)**. The tab-separated format is gone
- Fixed: a click on a tab was sometimes ignored while a query ran
- Fixed: in the suggestion list, the letters matching what you typed vanished on the chosen row
- Fixed: the button in a notification was hard to read when pointed at
- The progress bar is full and green when a query stops at the row limit
- Suggestions put names such as `order` in double quotes, as Trino needs
- Settings: "AI" is now **AI & MCP**, and shows how to connect AI apps whichever AI you use

Adding queries to a Trino table and the AI services other than Claude Code have been tested against stand-ins, not with every real account or server.
