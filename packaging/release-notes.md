A local SQL workbench for Trino. It runs on your own computer and opens in your browser. **New in 0.4.6:** save queries to a Trino table with one click, a fix for the first query failing after a break, and a better Mac version.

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

What changed since 0.3.0:

- Fixed: the first query after a break could fail with "Couldn't reach …", and work the second time. A query is still never sent twice
- Fixed: the editor's right-click menu had no background
- Saved queries can be added to a Trino table in your own schema, next to or instead of a Google Sheet. Set it up once in Settings, My queries
- Settings: "Query base" and "Google Sheet" are now one page, **My queries**
- Mac: saved passwords and keys are now encrypted, with the key in your Keychain. After an update, macOS may ask once whether QHutch may use it; choose **Always Allow**
- Mac: an icon in the menu bar shows that QHutch is running, with the network address and Quit
- Clearer file names for each system, for these downloads and for starting from source
- On Linux, saved passwords are readable only by your user but **not encrypted**

The Mac and Linux versions are tested automatically on GitHub's computers. Nobody has used them day to day yet, so please report problems. Security software on work computers may block new unsigned apps, above all when you switch on starting at sign-in; ask your IT team if that happens.

Adding to a Trino table, adding to Google Sheets and the AI services other than Claude Code have been tested against stand-ins, not with every real account or server.
