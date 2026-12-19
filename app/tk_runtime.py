"""Shared Tk startup for the Windows launcher and standalone entry points."""
import os
import sys
from pathlib import Path
import tkinter as tk


if sys.platform == 'win32':
    tcl_root = Path(sys.base_prefix) / 'tcl'
    for variable, directory, script in (
        ('TCL_LIBRARY', f'tcl{tk.TclVersion}', 'init.tcl'),
        ('TK_LIBRARY', f'tk{tk.TkVersion}', 'tk.tcl'),
    ):
        library = tcl_root / directory
        if (library / script).is_file():
            os.environ.setdefault(variable, str(library))
