@echo off
rem Windows wrapper: fb2k scan --apk <apk>
rem (no make on a default Windows box, so this is the equivalent of `make <target>`)
setlocal
cd /d "%~dp0"
set TARGET=%1
if "%TARGET%"=="" goto help
shift
if "%TARGET%"=="key"     ( py -3 -m fb2kl10n key & goto :eof )
if "%TARGET%"=="scan"    ( py -3 -m fb2kl10n scan %* & goto :eof )
if "%TARGET%"=="preview" ( py -3 -m fb2kl10n preview %* & goto :eof )
if "%TARGET%"=="build"   ( py -3 -m fb2kl10n build %* & goto :eof )
if "%TARGET%"=="verify"  ( py -3 -m fb2kl10n verify %* & goto :eof )
if "%TARGET%"=="test"    ( py -3 -m fb2kl10n test %* & goto :eof )
if "%TARGET%"=="clean"   ( rmdir /s /q build 2>nul & goto :eof )
:help
echo fb2k key
echo fb2k scan    --apk foobar2000-mobile.apk [--lang zh_CN]
echo fb2k preview [--lang zh_CN]
echo fb2k build   --apk foobar2000-mobile.apk [--lang zh_CN] [-o out.apk]
echo fb2k verify  build\xxx.apk
echo fb2k test    build\xxx.apk
