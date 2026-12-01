import re, sys, collections
sys.path.insert(0, '.')
from fb2kl10n import po

e = po.load('po/zh_CN.po')
elf = [x for x in e if x.ctxt == 'elf']

SQL = re.compile(r'\b(SELECT|INSERT|UPDATE|DELETE FROM|CREATE TABLE|WHERE|ORDER BY)\b')
FMT = re.compile(r'%[-+ 0-9.*]*[sdfiuxX]')
PATHY = re.compile(r'^(/|[A-Za-z]:\\|\./)|\.(so|db|sqlite|cpp|h|c|hpp|txt|xml|json|ini|log)$')
CODEC = re.compile(r'^(FLAC|MP3|AAC|ALAC|WAV|AIFF|Ogg|Opus|Vorbis|APE|WMA|DSD|PCM|'
                   r'ID3|LAME|Musepack|Speex|AC-3|DTS|Matroska|MP4|WebM|PNG|JPEG|'
                   r'GIF|BMP|TIFF|ZIP|RAR|7z|Vorbis|Opusfile|Speex|TTA|TAK|WavPack|'
                   r'Monkey|OptimFROG|Shorten|MusePack)', re.I)
TECHKEY = re.compile(r'\b(thread|mutex|buffer|pointer|null|assert|mmap|callback|'
                     r'threadsafe|refcount|semaphore|allocator|invalid handle)\b', re.I)
LOGISH = re.compile(r':\s*$|^[A-Z][a-z]+ [A-Z][a-z]+:|^\w+: ')

TOPICS = [
    ('播放列表', r'playlist|queue|shuffle|repeat|track order|now playing|seek'),
    ('媒体库/索引', r'media library|index|scan|rescan|album|artist|folder|tag|'
                    r'metadata|replaygain|remove dead'),
    ('网络/服务器', r'network|ftp|upnp|http|server|port|socket|host|url|proxy|'
                    r'dlna|samba|smb|webdav|radio|stream'),
    ('音频输出/DSP', r'dsp|equalizer|output|samplerate|bit depth|buffer|volume|'
                     r'gapless|crossfade|resampler|limiter|gain'),
    ('皮肤/界面', r'skin|theme|font|colour|color|layout|icon|widget|dialog|button'),
    ('设置/高级', r'preferences|advanced|setting|option|enable|disable|toggle'),
    ('文件/格式', r'file|format|codec|decoder|encoder|tag|metadata|bitrate|channel'),
    ('TuneFUSION', r'tunefusion|pairing|pair|passcode|discovery'),
]

def bucket(s):
    if SQL.search(s):       return 'skip: SQL'
    if FMT.search(s):       return 'skip: format string'
    if PATHY.search(s):     return 'skip: path/filename'
    if CODEC.match(s):      return 'skip: codec name'
    if TECHKEY.search(s):   return 'skip: internal'
    if LOGISH.search(s):    return 'maybe: log/prefix'
    if len(s) > 70:         return 'maybe: long prose'
    if re.match(r'^[A-Z0-9][A-Za-z0-9 \'\-.,/&+()!?]*$', s):
        return 'translate: label/sentence'
    return 'maybe: other'

b = collections.Counter()
for x in elf:
    b[bucket(x.msgid)] += 1
print('== elf 3491 条按"值不值得翻"分类 ==')
for k, n in b.most_common():
    print('  %-26s %4d' % (k, n))

print('\n== elf 中已可识别的主题分布（启发式）==')
topic = collections.Counter()
for x in elf:
    s = x.msgid.lower()
    for name, pat in TOPICS:
        if re.search(pat, s):
            topic[name] += 1
            break
    else:
        topic['其它/未归类'] += 1
for k, n in topic.most_common():
    print('  %-14s %4d' % (k, n))

print('\n== 各层完成度 ==')
for layer in ('elf', 'arsc', 'layout'):
    items = [x for x in e if x.ctxt == layer]
    done = sum(1 for x in items if x.msgstr)
    print('  %-7s %4d 条，已译 %d (%.1f%%)' % (layer, len(items), done, 100*done/len(items)))
