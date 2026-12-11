# Build from source

This source matches the Python modules in Nyah Build 14201. The entry point is `engine/original_entry.py`.

Use Python 3.13 for Windows with Tcl/Tk installed. From the repository root:

```powershell
Set-Location engine
python -m pip install -r requirements-build.txt
python .\prepare_tk_build.py
python -m PyInstaller .\Velocity.Python.spec
```

The spec packages the included native collision helper and visual assets. Map collision export requires a separate Source2Viewer CLI installation. The previous standalone updater is absent from this build.
