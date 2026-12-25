A local SQL workbench for Trino. It runs on your own computer and opens in your browser. **New in 0.3.0:** Mac and Linux, access from other devices, and one-click archiving to a Google Sheet.

| Your computer | Download |
| --- | --- |
| Windows | `QHutch.exe` |
| Mac with an M-series chip | `QHutch-mac-apple-silicon.zip` |
| Mac with an Intel chip | `QHutch-mac-intel.zip` |
| Linux, 64-bit Intel or AMD | `qhutch-linux-x86_64.tar.gz` |

If the M-series file isn't in the list yet, it is waiting for GitHub to test it and will be added here. Until then the Intel version should also run on an M-series Mac, through Apple's Rosetta.

There is nothing else to install. The apps aren't signed, so Windows and Mac ask you to confirm the first time:

- **Windows:** double-click it. If "Windows protected your PC" appears, choose **More info**, then **Run anyway**.
- **Mac:** unzip it, move QHutch to **Applications** and open it. When macOS says it can't check the app, press **Done**, then go to **System Settings, Privacy & Security** and press **Open Anyway**.
- **Linux:** run `tar -xzf qhutch-linux-x86_64.tar.gz`, then `./qhutch`. Needs glibc 2.35 or newer, such as Ubuntu 22.04.

GitHub built these files from this source. `SHA256SUMS.txt` lets you check a download.

What changed:

- Mac and Linux versions, tested automatically on GitHub's computers. Nobody has used them day to day yet, so please report problems.
- Other devices on your private network can open QHutch, after entering an access code. Off unless you switch it on in Settings, Network
- Windows: an icon by the clock shows that QHutch is running, with the network address and Quit. Start menu and desktop icons are in Settings, Start and stop
- The AI panel also works with OpenRouter (sign in), OpenAI, Gemini, Groq, Mistral, DeepSeek, the Claude API, and models on your own computer through Ollama or LM Studio
- Mistakes are underlined while you type, three more themes, and a left panel that shows full table names and can be hidden (Alt+B)
- Pivot tables and charts of the rows you fetched, saved as CSV or PNG
- Google Sheet archive: choose the sheet and columns once, then add a query with one click
- Queries fetch 1,000 rows unless you choose another number in Settings, Editor. Downloads offer to fetch the rest
- Parquet downloads now work in the packaged app
- QHutch can start by itself when you sign in, now on all three systems (Settings, Start and stop)
- On Mac and Linux, saved passwords are readable only by your user but **not encrypted**. On Windows they are encrypted.

Still new: adding to Google Sheets and the AI services other than Claude Code have been tested against stand-ins, not with every real account. Try the sheet on a copy first.
