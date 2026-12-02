# Driver: pdgdrive.exe

`pdgdrive.exe` is a small Win32 program that drives `Pdg2Pic.exe` by messages.
It runs under the **same Wine prefix** as Pdg2Pic, so plain Win32 APIs work
against the real windows. Message-level automation is deliberately used
instead of coordinate-based mouse input.

## Implemented message flow

1. **Configure**: write the confirmed `Pdg2Pic.ini` switches before launch;
   paths are passed through the UI rather than the INI parser.
2. **Locate**: find the real `Pdg2Pic` top-level window and its controls by
   class, title and verified control ID.
3. **Input**: open the application's source-folder picker with control 1000
   and walk its folder tree using cross-process `TVM_*` messages. The worker
   stages each book as a real directory on the Wine desktop because symlinks
   and injected edit-control paths are not reliable in this picker.
4. **Start**: click the start-conversion button with `BM_CLICK` and dismiss
   the modal statistics dialog.
5. **Wait**: watch the known output locations, wait for the PDF size to become
   stable, enforce a timeout, and close the application on every exit path.
6. **Report**: copy the PDF into the per-job staging directory and print
   `COLLECT=result.pdf`, or print `PDF=<path>` if that copy is unavailable.

The recon utilities `windowdump.exe` and `clickdump.exe` enumerate windows and
controls. They are development tools, not part of the conversion API.

## Build (cross-compile, no Windows machine needed)

From the repository root:

```bash
make -C driver
```

This requires `gcc-mingw-w64-i686`. The Dockerfile builds all three tools
automatically at image build time.

## Verifying the dialog layout

Run the application under Wine/Xvfb, then use `windowdump.exe` to enumerate
top-level windows and child controls. Control IDs are read with
`GetDlgCtrlID` from live dialogs, never inferred from screen coordinates.
`scripts/recon.sh` provides a containerized starting point.
