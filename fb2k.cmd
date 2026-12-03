@echo off
rem Windows wrapper: fb2k fetch / fb2k scan / fb2k build
rem (no make on a default Windows box, so this is the equivalent of `make <target>`)
setlocal
cd /d "%~dp0"
set TARGET=%1
if "%TARGET%"=="" goto help
shift
if "%TARGET%"=="key"     ( py -3 -m fb2kl10n key & goto :eof )
if "%TARGET%"=="fetch"   ( py -3 -m fb2kl10n fetch %* & goto :eof )
if "%TARGET%"=="scan"    ( py -3 -m fb2kl10n scan %* & goto :eof )
if "%TARGET%"=="preview" ( py -3 -m fb2kl10n preview %* & goto :eof )
if "%TARGET%"=="build"   ( py -3 -m fb2kl10n build %* & goto :eof )
if "%TARGET%"=="lint"    ( py -3 -m fb2kl10n lint %* & goto :eof )
if "%TARGET%"=="verify"  ( py -3 -m fb2kl10n verify %* & goto :eof )
if "%TARGET%"=="test"    ( py -3 -m fb2kl10n test %* & goto :eof )
if "%TARGET%"=="clean"   ( rmdir /s /q build 2>nul & goto :eof )
:help
echo fb2k key
echo fb2k fetch   [--abi arm64^|arm32^|x86_64] [--version 2.26.3] [--force]
echo fb2k scan    --apk src\foobar2000-mobile-v2.26.3-arm64.apk [--lang zh_CN]
echo fb2k preview [--lang zh_CN]
echo fb2k build   [--apk ...] [--abi arm64] [--all] [--release 1] [--lang zh_CN] [-o out.apk]
echo fb2k lint
echo fb2k verify  build\xxx.apk
echo fb2k test    build\xxx.apk
