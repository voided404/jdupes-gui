# jdupes-gui
A simple yet complete gtk3 interface for https://github.com/jbruchon/jdupes

## Dependencies
You will need python3 and the pygobject library available from pip.

```sudo pip3 install pygobject``` 

## Running
Make the script executable: ```chmod +x jdupes-gui```

Then run ```./jdupes-gui```

## Windows
Run it from an MSYS2 **MINGW64** shell. Install the dependencies there, put `jdupes.exe` on the PATH, and start the app:

```
pacman -S mingw-w64-x86_64-python-gobject mingw-w64-x86_64-gtk3 mingw-w64-x86_64-python-send2trash
./jdupes-gui
```

To build an installer or a portable folder with everything bundled, run `packaging/windows/build-windows.sh` from the same shell. See `packaging/windows/README.md`.

## Progress and responsiveness
jdupes runs in a background thread, so the window stays responsive while it searches. While it runs, a progress bar shows jdupes' scanning and hashing progress, and the Run button is disabled. Closing the window stops a running search.

## Known issues
Deleting files still runs on the GUI thread, so the window can pause briefly while a large batch is removed.

File names that are not valid UTF-8 cannot be shown, so a search that finds one stops with an error message.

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

