"""Stage Tcl/Tk and fail the build if the GUI toolkit cannot initialize."""
import json,os,shutil,sys
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
source=Path(sys.base_prefix)/'tcl'
stage=Path('build-tk')
tcl_dir=next(path for path in source.iterdir() if path.is_dir() and (path/'init.tcl').is_file())
tk_dir=next(path for path in source.iterdir() if path.is_dir() and (path/'tk.tcl').is_file())
for name in (tcl_dir.name,tk_dir.name,'tcl8'):
    if (source/name).is_dir():shutil.copytree(source/name,stage/name,dirs_exist_ok=True,copy_function=shutil.copyfile)
environment={'TCL_LIBRARY':(stage/tcl_dir.name).as_posix(),'TK_LIBRARY':(stage/tk_dir.name).as_posix()}
for key,value in environment.items():os.environ[key]=value
import tkinter
root=tkinter.Tk();root.withdraw();root.update();root.destroy()
(stage/'environment.json').write_text(json.dumps(environment))
print('Tkinter/Tcl/Tk GUI preflight passed; staged runtime data will be bundled.')
