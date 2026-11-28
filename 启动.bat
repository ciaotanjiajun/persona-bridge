@echo off
chcp 65001 >nul
rem 启动协议端（persona-bridge）· Windows
rem 跟 Linux 的 启动.sh 对应 —— Windows 没 systemd，直接起 python 后台进程。
rem 注入只在 Linux 做（要写自己的注入）；Windows 上协议端直接跑、不注入。
rem   启动.bat                    起 QQ 协议端（喵呜 1508472365，:3000）
rem   启动.bat status             看现在跑没跑
rem   启动.bat qq 1508472365      起指定平台 + 账号
rem   启动.bat bili 3747577092640393
rem   启动.bat dy 3911427406435783
rem 平台：qq / bili（哔哩哔哩） / dy（抖音）；账号不传用 QQ 默认 1508472365。
rem 停：停止.bat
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

if /i "%~1"=="status" goto :status

set "PLAT=%~1"
set "ACCT=%~2"
if "%PLAT%"=="" set "PLAT=qq"
if "%ACCT%"=="" set "ACCT=1508472365"

rem 平台 → 目录（跟 连接/ 同款目录名）
set "DIR="
if /i "%PLAT%"=="qq" set "DIR=QQ"
if /i "%PLAT%"=="bili" set "DIR=哔哩哔哩"
if /i "%PLAT%"=="dy" set "DIR=抖音"
if /i "%PLAT%"=="QQ" set "DIR=QQ"
if /i "%PLAT%"=="哔哩哔哩" set "DIR=哔哩哔哩"
if /i "%PLAT%"=="抖音" set "DIR=抖音"
if "%DIR%"=="" (
  echo 不认识的平台：%PLAT% ^(用 qq / bili / dy^)
  pause
  exit /b 2
)

echo 启动 %DIR% 协议端 ^(%ACCT%^)…
start "persona-bridge-%PLAT%-%ACCT%" /min /d "%~dp0%DIR%\协议层" %PY% "%~dp0%DIR%\协议层\协议端.py" --账号 %ACCT%
echo ✅ %DIR%/%ACCT% 协议端已启动（后台窗口 persona-bridge-%PLAT%-%ACCT%）
echo    动作接口 :3000 要等 QQ 主进程被注入才开（注入只在 Linux）。
exit /b 0

:status
echo ===== persona-bridge 协议端状态 =====
set "ANY="
for %%P in ("协议端.py --账号 1508472365:QQ 1508472365" "协议端.py --账号 3747577092640393:哔哩哔哩 3747577092640393" "协议端.py --账号 3911427406435783:抖音 3911427406435783") do (
  for /f "tokens=1,2 delims=:" %%A in (%%P) do (
    set "PAT=%%~A"
    set "NAM=%%~B"
    setlocal enabledelayedexpansion
    set "FOUND="
    for /f "skip=1" %%X in ('wmic process where "CommandLine like '%%!PAT%%'" get ProcessId 2^>nul') do set "FOUND=%%X"
    if defined FOUND (
      echo   !NAM!  运行中^(pid !FOUND!^)
      set "ANY=1"
    ) else (
      echo   !NAM!  没在跑
    )
    endlocal
  )
)
exit /b 0
