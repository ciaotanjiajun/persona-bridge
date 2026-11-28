@echo off
chcp 65001 >nul
rem 停止协议端（persona-bridge）· Windows
rem Windows 没 systemd：按命令行特征找进程再 taskkill（不误杀别的 python）。
rem   停止.bat                停 QQ 协议端（喵呜 1508472365）
rem   停止.bat qq 1508472365  停指定平台 + 账号
rem   停止.bat bili 3747577092640393
rem   停止.bat dy 3911427406435783
rem   停止.bat all            停所有协议端
rem 起：启动.bat
setlocal enabledelayedexpansion
cd /d "%~dp0"

if /i "%~1"=="all" goto :stop_all

set "PLAT=%~1"
set "ACCT=%~2"
if "%PLAT%"=="" set "PLAT=qq"
if "%ACCT%"=="" set "ACCT=1508472365"
set "PAT=协议端.py --账号 %ACCT%"
set "NAM=%PLAT% %ACCT%"
call :kill_pat "!NAM!" "!PAT!"
exit /b 0

:stop_all
for %%P in ("1508472365:QQ" "3747577092640393:哔哩哔哩" "3911427406435783:抖音") do (
  for /f "tokens=1,2 delims=:" %%A in (%%P) do (
    call :kill_pat "%%~B %%~A" "协议端.py --账号 %%~A"
  )
)
exit /b 0

:kill_pat
rem %1=显示名 %2=命令行特征
set "NAM=%~1"
set "PAT=%~2"
set "FOUND=0"
for /f "skip=1" %%X in ('wmic process where "CommandLine like '%%!PAT%%'" get ProcessId 2^>nul') do (
  if not "%%X"=="" (
    set "FOUND=1"
    echo 停止 !NAM! ^(pid %%X^)…
    taskkill /f /pid %%X >nul 2>nul
  )
)
if "!FOUND!"=="1" (
  echo ✅ !NAM! 已停止
) else (
  echo ^(!NAM! 本来就没在跑^)
)
exit /b 0
