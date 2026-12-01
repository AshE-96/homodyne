#!/usr/bin/env python3
"""Write approved Desk cards into the live idea bank (channel/idea-bank-live-fa.md).

The Desk is the private editorial engine on m2gh.ir. Every card you approve
there is pulled here and rendered between the desk:start / desk:end markers,
so the bank is regenerated the same way every time. Text outside the markers
is yours and is never touched.

Setup (once):
    private/desk/token   the server's DESK_API_TOKEN (git-ignored)
    private/desk/url     optional, default https://m2gh.ir

Usage:
    make desk                         pull, write, mark exported
    python3 scripts/desk-sync.py --dry-run
    python3 scripts/desk-sync.py --json cards.json   render from a saved export
    python3 scripts/desk-sync.py --selftest
"""
import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / 'channel' / 'idea-bank-live-fa.md'
START, END = '<!-- desk:start -->', '<!-- desk:end -->'
BANNED = ['انقلابی', 'باورنکردنی', 'همه‌چیز را عوض کرد', 'رازی که نمی‌گویند']
WINDOW = {
    'now': '🔴 فوری',
    'week': '🟠 این هفته',
    'evergreen': '🟢 همیشگی',
    'wait': '🔵 صبر کن',
}
RUBRIC = [('audience', 'مخاطب', 30), ('buildable', 'ساخت', 25), ('tension', 'تنش', 25), ('international', 'بین‌المللی', 20)]
KIND = {
    'news': 'خبر', 'youtube': 'یوتیوب', 'hn': 'Hacker News', 'hf_paper': 'Hugging Face Papers', 'hf_model': 'Hugging Face',
    'github': 'GitHub', 'reddit': 'Reddit', 'gtrends': 'Google Trends', 'gtrends_ir': 'Google Trends ایران',
    'news_fa': 'خبر فارسی', 'yt_fa': 'یوتیوب فارسی', 'telegram': 'تلگرام',
}

HEADER = f"""<div dir="rtl">

# هومودین · بانک ایدهٔ زنده

> کارت‌هایی که هر روز از خبرها، ترندها و ایده‌های محمد ساخته و **تأیید** شده‌اند. هر کارت با قواعد سند مرجع هومودین (Master Context v2) سنجیده شده است: مرز موضوعی ۷.۱، چهار قول، قالب‌های ۷.۲، امتیاز ۱۱.۱ (زیر ۶۰ وارد تقویم نمی‌شود) و دروازهٔ Signal Check در ۱۰.۳.
> **زمان انتشار** وضعیتِ روز تأیید است: 🔴 فوری یعنی اولین روایت جدی فارسی ارزش داشت، 🟠 یعنی همان هفته، 🟢 یعنی کهنه نمی‌شود، 🔵 یعنی هنوز چیزی برای اجرا نیست.
> متن کارت‌ها را مدل نوشته است. پیش از ساخت، منبع اولیه و هر عدد را خودت باز کن و تأیید کن؛ جای خالی منبع `[VERIFY]` دارد.
> بیرون از دو نشانگر زیر آزادانه بنویس. داخلشان را `make desk` هر بار از نو می‌سازد؛ کارتی را که می‌خواهی دستی ویرایش کنی، بیرون از نشانگرها کپی کن.

{START}
{END}

</div>
"""


def fa(n):
    return str(n).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))


def cell(text):
    """One table cell: no newlines, escaped pipes."""
    return re.sub(r'\s+', ' ', str(text or '')).replace('|', '\\|').strip()


def link(name, url):
    name = cell(name) or url
    return f'[{name}]({url})' if url else name


def article_line(a):
    """The m2gh.ir article half of a card, one line ('' when the card has none)."""
    if not a.get('title') or not a.get('total'):
        return ''
    parts = [f"«{cell(a['title'])}»", f"ارزش {fa(a.get('total', 0))} از ۱۰۰"]
    if a.get('keyword'):
        parts.append(f"کلیدواژه «{cell(a['keyword'])}»")
    if a.get('evidence'):
        parts.append(cell(a['evidence']))
    return ' · '.join(parts)


def render_card(c):
    s = c.get('scores') or {}
    score = ' · '.join(f'{label} {fa(s.get(k, 0))}/{fa(mx)}' for k, label, mx in RUBRIC)
    when = WINDOW.get(c.get('window'), c.get('window', ''))
    if c.get('deadline'):
        when += f" · {'بازبینی' if c.get('window') == 'wait' else 'تا'} {c['deadline']}"
    src = c.get('primarySource') or {}
    origin = 'ایدهٔ خود محمد' if c.get('origin') == 'idea' else 'خبر و ترند'
    if c.get('subject'):
        origin += f": {cell(c['subject'])}"
    rows = [
        ('قالب', c.get('format')),
        ('ارزش', f"**{fa(c.get('total', 0))}** از ۱۰۰ · {score}"),
        ('زمان انتشار', when),
        ('زاویه', c.get('angle')),
        ('چرا الان', c.get('whyNow')),
        ('منبع اولیه', link(src.get('name'), src.get('url')) if src.get('url') else cell(src.get('name')) or 'پیدا نشده [VERIFY]'),
        ('آزمایش', c.get('artifact')),
        ('مرز ادعا', c.get('claimBoundary')),
        ('تصمیم محصولی', c.get('decision')),
        ('هوک', c.get('hook')),
        ('تامبنیل', f"«{cell(c['thumbnail'])}»" if c.get('thumbnail') else ''),
        ('۲۴ ساعت اول', c.get('fastTrack')),
        ('پوشش فارسی', c.get('faGapNote')),
        ('مقالهٔ m2gh', article_line(c.get('article') or {})),
        ('خاستگاه', f"{origin} · تأیید {(c.get('decidedAt') or c.get('day') or '')[:10]}"),
        ('یادداشت', c.get('note')),
    ]
    out = [f"### D-{c['id']} · {cell(c.get('question'))}", '']
    if c.get('questionEn'):
        out += [f"*{cell(c['questionEn'])}*", '']
    out += ['| | |', '|---|---|']
    out += [f'| {k} | {v if k in ("منبع اولیه", "ارزش", "تامبنیل") else cell(v)} |' for k, v in rows if v]
    extra = [x for x in c.get('sources') or [] if x.get('url') != src.get('url')]
    if extra:
        out += ['', 'سیگنال‌ها:']
        for x in extra[:5]:
            kind = KIND.get(x.get('kind'), x.get('kind', ''))
            where = kind if cell(x.get('source')) in ('', kind) else f"{kind}، {cell(x.get('source'))}"
            out.append(f"- {link(x.get('title', '')[:120], x.get('url'))} — {where}، {x.get('date', '')}")
    if c.get('origin') == 'idea' and c.get('ideaNotes'):
        out += ['', f"یادداشت اصلی ایده: {cell(c['ideaNotes'])[:600]}"]
    return '\n'.join(out)


def render(cards):
    if not cards:
        return 'هنوز کارتی تأیید نشده است.'
    cards = sorted(cards, key=lambda c: (c.get('decidedAt') or c.get('day') or ''), reverse=True)
    head = ['| D | سؤال | قالب | ارزش | زمان انتشار | تأیید |', '|---|---|---|:-:|---|---|']
    for c in cards:
        when = WINDOW.get(c.get('window'), '')
        if c.get('deadline'):
            when += f" · {c['deadline']}"
        head.append(f"| [D-{c['id']}](#d-{c['id']}) | {cell(c.get('question'))} | {cell(c.get('format'))} | {fa(c.get('total', 0))} | {when} | {(c.get('decidedAt') or '')[:10]} |")
    body = [f'<a id="d-{c["id"]}"></a>\n\n{render_card(c)}' for c in cards]
    return '\n'.join(head) + '\n\n' + '\n\n---\n\n'.join(body)


def write_bank(path, cards):
    text = path.read_text(encoding='utf-8') if path.exists() else HEADER
    if START not in text or END not in text:
        text = text.rstrip() + f'\n\n{START}\n{END}\n'
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    new = f'{before}{START}\n\n{render(cards)}\n\n{END}{after}'
    changed = new != text
    if changed:
        path.write_text(new, encoding='utf-8')
    return changed


def config():
    token = os.environ.get('DESK_API_TOKEN', '').strip()
    tf = ROOT / 'private' / 'desk' / 'token'
    if not token and tf.exists():
        token = tf.read_text(encoding='utf-8').strip()
    url = os.environ.get('DESK_URL', '').strip()
    uf = ROOT / 'private' / 'desk' / 'url'
    if not url and uf.exists():
        url = uf.read_text(encoding='utf-8').strip()
    return (url or 'https://m2gh.ir').rstrip('/'), token


def call(base, token, method='GET', payload=None):
    req = urllib.request.Request(
        f'{base}/api/desk/export',
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json', 'User-Agent': 'homodyne-desk-sync/1.0'},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            sys.exit('desk-sync: the server refused the token (404). Check DESK_API_TOKEN on the server and private/desk/token here.')
        sys.exit(f'desk-sync: HTTP {err.code} from {base}')
    except urllib.error.URLError as err:
        sys.exit(f'desk-sync: cannot reach {base}: {err.reason}')


def warn_banned(cards):
    for c in cards:
        text = json.dumps(c, ensure_ascii=False)
        hits = [w for w in BANNED if w in text]
        if hits:
            print(f"  warning D-{c['id']}: banned wording {', '.join(hits)} (episode bible)")


def selftest():
    card = {
        'id': 7, 'day': '2026-11-27', 'origin': 'story', 'subject': 'Gemini 3 launches', 'question': 'جمنای ۳ فارسی را بهتر | می‌فهمد؟',
        'questionEn': 'Does Gemini 3 understand Persian better?', 'format': 'Signal Check', 'angle': 'دو مدل، ۵۰ پرسش.',
        'scores': {'audience': 24, 'buildable': 20, 'tension': 18, 'international': 14}, 'total': 76, 'window': 'now',
        'deadline': '2026-11-29', 'whyNow': 'دیروز منتشر شد.', 'primarySource': {'name': 'Model card', 'url': 'https://example.com/card.pdf'},
        'artifact': '۵۰ پرسش فارسی', 'claimBoundary': 'فقط همین ۵۰ پرسش.', 'decision': 'مدل کوچک کافی است؟', 'hook': 'این دو جواب را ببین.',
        'thumbnail': 'کدام درست است؟', 'fastTrack': 'Short ۴۵ ثانیه‌ای', 'faGapNote': 'هنوز ویدیوی فارسی جدی نیست.', 'note': '',
        'article': {'title': 'مدل کوچک یا بزرگ؟', 'total': 71, 'keyword': 'مدل کوچک', 'evidence': 'Search Console: no impressions yet'},
        'decidedAt': '2026-11-27T10:00:00Z', 'exportedAt': None, 'ideaNotes': '',
        'sources': [{'title': 'Gemini 3', 'url': 'https://blog.example.com/g3', 'source': 'Google', 'kind': 'news', 'date': '2026-11-26'}],
    }
    md = render([card])
    assert '| [D-7](#d-7) |' in md and '۷۶' in md and '\\|' in md, md
    assert '[Model card](https://example.com/card.pdf)' in md
    assert '🔴 فوری · تا 2026-11-29' in md
    assert 'مقالهٔ m2gh' in md and '«مدل کوچک یا بزرگ؟»' in md and '۷۱' in md, md
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / 'bank.md'
        p.write_text(HEADER.replace(END, END + '\n\nmy own notes'), encoding='utf-8')
        assert write_bank(p, [card])
        assert not write_bank(p, [card]), 'second run must be a no-op'
        text = p.read_text(encoding='utf-8')
        assert 'my own notes' in text and text.count(START) == 1
    print('desk-sync selftest ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--json', help='render from a saved /api/desk/export response instead of the server')
    ap.add_argument('--dry-run', action='store_true', help='print what would change; write nothing, mark nothing')
    ap.add_argument('--selftest', action='store_true')
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.json:
        cards = json.loads(Path(args.json).read_text(encoding='utf-8'))['cards']
        base = token = None
    else:
        base, token = config()
        if not token:
            sys.exit('desk-sync: no token. Put the server DESK_API_TOKEN into private/desk/token (git-ignored).')
        cards = call(base, token)['cards']
    warn_banned(cards)
    fresh = [c['id'] for c in cards if not c.get('exportedAt')]
    if args.dry_run:
        print(render(cards))
        print(f'\n{len(cards)} approved cards, {len(fresh)} new. Dry run: nothing written.')
        return
    changed = write_bank(BANK, cards)
    rel = BANK.relative_to(ROOT)
    print(f'{rel}: {len(cards)} approved cards, {len(fresh)} new' + ('' if changed else ' (no change)'))
    if fresh and token:
        call(base, token, 'POST', {'ids': fresh})
        print(f'marked {len(fresh)} as exported on the Desk')


if __name__ == '__main__':
    main()
