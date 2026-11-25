@echo off
chcp 65001 >nul
rem 连接控制台 · 快捷入口（Windows）
rem 逻辑全在 ..\连接\共享\控制台入口.py：起服务 -> 等端口 -> 开浏览器。
rem 这个文件存成 UTF-8（无 BOM）+ chcp 65001；老系统上中文路径若乱码，改存成 GBK/cp936。
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo 找不到 Python ^(需要 3.8+^)：装一个 python.org 的包，装的时候勾上 Add python.exe to PATH
  pause
  exit /b 127
)
%PY% "%~dp0..\连接\共享\控制台入口.py" 连接 %*
if errorlevel 1 pause
