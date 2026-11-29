@echo off
rem Builds tree-sitter and the grammars that cdec reads. Run once after a clone.
rem It needs Visual Studio with the C++ tools, and git on PATH.
rem Set VCVARS to choose the toolchain. Else the script finds one.
rem The script skips a part that is already built. Delete the folder to build it again.
rem
rem The grammar tags are the versions that the Python cdec pins. The lock
rem digests hash the syntax trees, so another grammar version gives other digests.
setlocal
where cl.exe >nul 2>nul && goto :build
if not defined VCVARS if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -find VC\Auxiliary\Build\vcvars64.bat`) do set "VCVARS=%%i"
for %%v in (18 2022 2019) do for %%e in (BuildTools Community Professional Enterprise) do (
  if not defined VCVARS if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\%%v\%%e\VC\Auxiliary\Build\vcvarsall.bat" set "VCVARS=%ProgramFiles(x86)%\Microsoft Visual Studio\%%v\%%e\VC\Auxiliary\Build\vcvars64.bat"
  if not defined VCVARS if exist "%ProgramFiles%\Microsoft Visual Studio\%%v\%%e\VC\Auxiliary\Build\vcvarsall.bat" set "VCVARS=%ProgramFiles%\Microsoft Visual Studio\%%v\%%e\VC\Auxiliary\Build\vcvars64.bat"
)
if not defined VCVARS (echo No Visual Studio C++ tools found. Set VCVARS to vcvars64.bat. & exit /b 1)
call "%VCVARS%" >nul || exit /b 1
:build
cd /d "%~dp0vendor\odin-tree-sitter" || exit /b 1
if not exist tree-sitter\libtree-sitter.lib (odin run build -- install || exit /b 1)
call :grammar python https://github.com/tree-sitter/tree-sitter-python v0.23.6 || exit /b 1
call :grammar c_sharp https://github.com/tree-sitter/tree-sitter-c-sharp v0.23.5 -name:c_sharp || exit /b 1
call :grammar typescript https://github.com/tree-sitter/tree-sitter-typescript v0.23.2 -path:typescript -name:typescript || exit /b 1
call :grammar tsx https://github.com/tree-sitter/tree-sitter-typescript v0.23.2 -path:tsx -name:tsx || exit /b 1
call :grammar odin https://github.com/tree-sitter-grammars/tree-sitter-odin v1.3.0 || exit /b 1
call :grammar lua https://github.com/tree-sitter-grammars/tree-sitter-lua v0.5.0 || exit /b 1
call :grammar julia https://github.com/tree-sitter/tree-sitter-julia v0.23.1 || exit /b 1
echo tree-sitter and grammars are ready.
exit /b 0

:grammar
if exist parsers\%1\parser.lib exit /b 0
if exist parsers\%1 rmdir /s /q parsers\%1
rem A network failure is common: try three times.
for /l %%t in (1,1,3) do (
  odin run build -- install-parser -yes -parser:%2 -branch:%3 %4 %5 && exit /b 0
  if exist parsers\%1 rmdir /s /q parsers\%1
)
exit /b 1
