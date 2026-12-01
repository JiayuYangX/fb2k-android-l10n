"""adb helpers: install, launch, screenshot, crash check."""
import os
import shutil
import subprocess
import time

PKG = 'com.foobar2000.foobar2000'
ACT = PKG + '/.MainActivity'


def adb(*args, serial=None, check=True):
    exe = shutil.which('adb')
    if not exe:
        raise RuntimeError('adb not on PATH')
    cmd = [exe] + (['-s', serial] if serial else []) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError('adb %s failed:\n%s\n%s' % (' '.join(args), r.stdout, r.stderr))
    return r.stdout


def devices():
    return [l.split()[0] for l in adb('devices').splitlines()[1:] if l.strip()]


def install(apk, serial=None, clear=False):
    print(adb('install', '-r', apk, serial=serial).strip())
    if clear:
        adb('shell', 'pm', 'clear', PKG, serial=serial)


def launch(serial=None, wait=6):
    adb('shell', 'am', 'force-stop', PKG, serial=serial, check=False)
    adb('shell', 'am', 'start', '-n', ACT, serial=serial)
    time.sleep(wait)


def screenshot(path, serial=None):
    tmp = '/sdcard/_fb2k_shot.png'
    adb('shell', 'screencap', '-p', tmp, serial=serial)
    adb('pull', tmp, path, serial=serial)
    return path


def crashes(serial=None, since='1 minute ago'):
    out = adb('logcat', '-d', '-t', since, serial=serial, check=False)
    return [l for l in out.splitlines()
            if 'FATAL EXCEPTION' in l or 'Fatal signal' in l]
