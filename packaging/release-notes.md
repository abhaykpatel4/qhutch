A local SQL workbench for Trino. Runs on your own PC and opens in your browser.

**Windows:** download `QHutch.exe` below and double-click it. Nothing to install. The file isn't signed, so Windows may show a "Windows protected your PC" notice; choose **More info**, then **Run anyway**. To check the download, compare it with `QHutch.exe.sha256`. GitHub built it from this source.

**Mac, Linux, or from source:** see the README.

In this first release:

- Query tabs that run side by side, with live progress in % and a Kill button that ends the query on the cluster
- Suggestions for tables, columns, and joins you have used before
- Saved queries by project, which can also be added to a Google Sheet
- Optional Claude panel that uses your own Claude Code sign-in
- Optional start with Windows (Settings, Start and stop)

Still new: adding to Google Sheets and the Claude panel have been tested mainly against stand-ins. Try them on a copy of your sheet first.
