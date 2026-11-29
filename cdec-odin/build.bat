@echo off
rem Builds bin\cdec.exe, bin\cdec-mcp.exe and bin\cdec-dev.exe (the test tool).
rem Run build_tree_sitter.bat once before the first build.
setlocal
cd /d "%~dp0"
if not exist vendor\odin-tree-sitter\tree-sitter\libtree-sitter.lib (echo Run build_tree_sitter.bat first. & exit /b 1)
if not exist bin mkdir bin
set FLAGS=-collection:cdec=src -collection:deps=vendor -vet -strict-style -o:speed
odin build src\cli %FLAGS% -out:bin\cdec.exe || exit /b 1
odin build src\mcp %FLAGS% -out:bin\cdec-mcp.exe || exit /b 1
odin build tests\devtool %FLAGS% -out:bin\cdec-dev.exe || exit /b 1
rem The Python package ships the CLI as its Odin backend (`cdec set --backend odin`).
set PKG=..\src\code_constraints\_bin\windows-amd64
if not exist %PKG% mkdir %PKG%
copy /y bin\cdec.exe %PKG%\cdec-odin.exe >nul || exit /b 1
call :notices > %PKG%\THIRD_PARTY_NOTICES.txt
echo built bin\cdec.exe, bin\cdec-mcp.exe and bin\cdec-dev.exe
echo copied the backend to %PKG%\cdec-odin.exe
exit /b 0

:notices
echo cdec-odin.exe is the Odin port of code-constraints. It links tree-sitter and these grammars.
for %%f in (vendor\odin-tree-sitter\tree-sitter\LICENSE vendor\odin-tree-sitter\parsers\python\LICENSE vendor\odin-tree-sitter\parsers\c_sharp\LICENSE vendor\odin-tree-sitter\parsers\typescript\LICENSE vendor\odin-tree-sitter\parsers\tsx\LICENSE vendor\odin-tree-sitter\parsers\odin\LICENSE vendor\odin-tree-sitter\parsers\lua\LICENSE.md vendor\odin-tree-sitter\parsers\julia\LICENSE vendor\odin-cli\LICENSE vendor\odin-mcp\LICENSE vendor\odin-tree-sitter\LICENSE) do (
  echo.
  echo ==== %%f
  if exist %%f type %%f
)
exit /b 0
