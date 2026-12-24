A local SQL workbench for Trino. It runs on your own computer and opens in your browser. **New in 0.3.0: Mac and Linux.**

| Your computer | Download |
| --- | --- |
| Windows | `QHutch.exe` |
| Mac with an M-series chip | `QHutch-mac-apple-silicon.zip` |
| Mac with an Intel chip | `QHutch-mac-intel.zip` |
| Linux, 64-bit Intel or AMD | `qhutch-linux-x86_64.tar.gz` |

There is nothing else to install. The apps aren't signed, so Windows and Mac ask you to confirm the first time:

- **Windows:** double-click it. If "Windows protected your PC" appears, choose **More info**, then **Run anyway**.
- **Mac:** unzip it, move QHutch to **Applications** and open it. When macOS says it can't check the app, press **Done**, then go to **System Settings, Privacy & Security** and press **Open Anyway**.
- **Linux:** run `tar -xzf qhutch-linux-x86_64.tar.gz`, then `./qhutch`. Needs glibc 2.35 or newer, such as Ubuntu 22.04.

GitHub built these files from this source. `SHA256SUMS.txt` lets you check a download.

What changed:

- Mac and Linux versions, tested automatically on GitHub's computers. Nobody has used them day to day yet, so please report problems.
- QHutch can start by itself when you sign in, now on all three systems (Settings, Start and stop)
- On Mac and Linux, saved passwords are readable only by your user but **not encrypted**. On Windows they are encrypted.
