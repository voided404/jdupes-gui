# jdupes-gui
A simple yet complete gtk3 interface for https://github.com/jbruchon/jdupes

## Dependencies
You will need python3 and the pygobject library available from pip.

```sudo pip3 install pygobject``` 

## Running
Make the script executable: ```chmod +x jdupes-gui```

Then run ```./jdupes-gui```

## Windows
Download `jdupes-gui-portable-<version>.zip`, unzip it anywhere, and double-click `jdupes-gui.exe`. Nothing needs installing: the folder holds its own Python, GTK and jdupes. Keep the whole folder together. The auto-dedupe manager is `autodedupe-manager.exe` in the same folder.

To build the zip yourself, run `packaging/windows/build-windows.sh` from an MSYS2 **MINGW64** shell. See `packaging/windows/README.md`.

## Progress and responsiveness
jdupes runs in a background thread, so the window stays responsive while it searches. While it runs, a progress bar shows jdupes' scanning and hashing progress, and the Run button is disabled. **Cancel** stops a search; a search only reads files, so nothing is changed.

## Replacing duplicates
In the **3. Duplicate Files** tab, tick the copies you want to replace in each group and leave one copy unticked to keep it. Then:

- **Replace with links** replaces each ticked copy with a link to the unticked copy. The link type is chosen in the drop-down, and it defaults to **hard links**. Hard links share one copy of the data, so changing one file changes all of its links. Symbolic links break if the kept copy is moved or deleted.
- **Delete selected** deletes the ticked copies, or moves them to the trash.

Each link is created under a temporary name and then moved over the copy, so a file is never missing. Cancel stops after the file in progress. Files already handled stay handled, and the rest are left as they were.

After each operation a summary shows how much space was saved, and the bottom bar keeps a running total for the current search. Space is only freed when a file was its last name, so a copy that already has another name frees nothing. Moving a file to the trash frees nothing until the trash is emptied.

## Auto-dedupe
A separate program, `autodedupe/autodedupe-manager`, sets up USB sticks or folders that dedupe themselves. Once files stop being written, duplicates are replaced with hard links to one copy. A background watcher does the work, and a tray icon shows its state. Network shares and cloud-sync folders such as OneDrive and Google Drive are refused. See [autodedupe/README.md](autodedupe/README.md).

## Known issues
File names that are not valid UTF-8 cannot be shown, so a search that finds one stops with an error message.

On Windows, jdupes' progress is read through a pseudo console (Windows 10 version 1809 or later). Without one, the search still works and its messages are shown, but the progress bar only pulses.

# Screenshots
<p align="center">
  <img src="pictures/section_1.png">
</p>

<p align="center">
  <img src="pictures/section_2.png">
</p>

<p align="center">
  <img src="pictures/section_3.png">
</p>

