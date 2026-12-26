# -*- mode: python ; coding: utf-8 -*-
import re
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

VERSION = re.search(r'^VERSION\s*=\s*"([\d.]+)"', open('claude_tracker.py', encoding='utf-8').read(), re.M).group(1)
NUMBERS = tuple(int(n) for n in VERSION.split('.')) + (0,)

# Shown under Properties > Details. Unlabelled programs look more suspicious to antivirus.
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[StringFileInfo([StringTable('040904B0', [
              StringStruct('FileDescription', 'Claude Usage Tracker'),
              StringStruct('ProductName', 'Claude Usage Tracker'),
              StringStruct('OriginalFilename', 'ClaudeTracker.exe'),
              StringStruct('FileVersion', VERSION),
              StringStruct('ProductVersion', VERSION)])]),
          VarFileInfo([VarStruct('Translation', [1033, 1200])])])

a = Analysis(['claude_tracker.py'], hiddenimports=['pystray._win32'],
             excludes=['numpy', 'pytest', 'setuptools', 'pip'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
          name='ClaudeTracker', icon='icon.ico', version=version,
          console=False,
          # Not in Temp: cleanup tools empty it while the widget runs, and every request then fails.
          runtime_tmpdir=r'%LOCALAPPDATA%\Programs\ClaudeTracker\run',
          upx=False)        # UPX-packed files trigger antivirus and can corrupt DLLs
