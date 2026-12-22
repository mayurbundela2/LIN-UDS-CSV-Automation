@echo off
setlocal
cd /d "%~dp0"
if not exist build mkdir build
where javac >nul 2>nul
if errorlevel 1 (
  echo ERROR: javac not found. Install/use a JDK 8 and add its bin folder to PATH.
  exit /b 1
)
javac -cp "lib\*;build" -d build java\LinApiBridge.java
if errorlevel 1 (
  echo Java bridge compilation failed.
  exit /b 1
)
echo Java bridge compiled successfully.
