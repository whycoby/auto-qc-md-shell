@echo off
setlocal
if exist "%SystemRoot%\System32\chcp.com" "%SystemRoot%\System32\chcp.com" 65001 >nul
cd /d "%~dp0"

echo.
echo  美的平台自动填质检报告 - 一键构建单文件 exe
echo --------------------------------------------------

set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS_EXE%" set "PS_EXE=powershell.exe"

"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build.ps1" %*
set "BUILD_RC=%ERRORLEVEL%"

if not "%BUILD_RC%"=="0" (
  echo.
  echo [失败] 构建未完成，错误码 %BUILD_RC%。请把上面的错误信息发给维护者。
  if not defined MIDEA_NO_PAUSE pause
  exit /b %BUILD_RC%
)

echo.
echo [完成] 单文件 exe 已生成在 dist 文件夹中。
if not defined MIDEA_NO_PAUSE pause
exit /b 0
