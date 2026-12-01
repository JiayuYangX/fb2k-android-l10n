"""fb2kl10n - localization pipeline for foobar2000 mobile (Android).

The package is deliberately small and split by *layer*, because foobar2000
mobile keeps its UI text in five different places:

    elf     NUL-terminated literals inside lib/arm64-v8a/libfoobar2000.so
    arsc    res/values/strings.xml (compiled into resources.arsc)
    layout  hard-coded android:text="..." in res/layout/*.xml
    smali   string constants in classes.dex
    skin    literals inside the .fbskin archives

`po/<lang>.po` is the only source of truth for translations.
"""
__version__ = '0.1.0'

LAYERS = ('elf', 'arsc', 'layout', 'smali', 'skin')
