@echo off
rem Launcher for both packages: uses the bundled python\ folder if present,
rem otherwise creates a private .venv with the Python installed on this PC.
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if exist "python\python.exe" (
  set "PYTHONHOME="
  set "PYTHONPATH="
  set "TCL_LIBRARY=%~dp0python\tcl\tcl8.6"
  set "TK_LIBRARY=%~dp0python\tcl\tk8.6"
  "python\python.exe" -EsB app.py
  goto done
)

if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    echo 没有找到 Python。请从 https://www.python.org/downloads/windows/ 安装 Python 3.11 或更新版本，
    echo 安装时勾选 "py launcher" 和 "tcl/tk"，然后重新双击本文件。
    echo 不想装 Python 的话，请下载带 Python 的完整版压缩包。
    goto failed
  )
  echo 第一次运行：正在准备运行环境，需要联网，大约一分钟…
  py -3 -m venv .venv
  if errorlevel 1 goto failed
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 (
    rmdir /s /q .venv
    goto failed
  )
)
".venv\Scripts\python.exe" -B app.py

:done
if errorlevel 1 goto failed
exit /b 0

:failed
pause
exit /b 1
