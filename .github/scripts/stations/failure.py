#!/usr/bin/env python3
"""Writes why an update did not go out, in Bulgarian, for the owner. The workflow puts the text into one issue, and GitHub mails it.

It prints the text. FAILURE is what generate.py or publish.py left with tell(), RUN is the address of the run. A failure that left nothing gets the text for "refused", so there is always a text.
"""

import datetime
import json
import os
import re

import gate
import releases
import summary

LINES, SITE, REFUSED, STOPPED = 'lines', 'site', 'refused', 'stopped'
# (month, day), both included: the time around Christmas, and the summer holidays of the schools.
HOLIDAYS = (((12, 20), (12, 31)), ((1, 1), (1, 10)), ((6, 15), (9, 14)))
NAMES = {'BUS': 'Автобуси', 'TRAM': 'Трамваи', 'TROLLEY': 'Тролеи'}
YES, NOT_SURE, NO = '✅', '❔', '⚠️'

NOTHING = '**Нищо.** Следващият опит е във вторник, %(next)s.'
OPEN = '1. Отвори [страницата на обновяването](https://github.com/zdravko-nestorov/Sofbus-24/actions/workflows/update-stations.yml)\n2. Натисни **Run workflow**\n3. Избери `publish`\n'
START = '%d. Натисни зеления бутон **Run workflow**'
ASK = '1. Отвори Claude за Софбус 24\n2. Дай му [това пускане](%(run)s)'
MISSING = 'Липсват **%(count)d линии**, а границата е %(limit)d:\n%(lines)s'

# kind: (why, the sign of the answer, is it normal, what to do)
CASES = {
    LINES: (MISSING, NOT_SURE, '**Не е сигурно.** Сега няма празници или ваканция, а толкова линии рядко спират наведнъж.',
            'Виж дали линиите наистина са спрени. Ако са:\n\n' + OPEN + '4. Сложи отметка на **The missing lines really stopped**\n' + START % 5),
    SITE: ('Сайтът на градския транспорт не отговори или не даде използваеми данни:\n%(reasons)s', YES, '**Да, случва се.**',
           NOTHING + '\n\nАко не искаш да чакаш, утре:\n\n' + OPEN + START % 4),
    REFUSED: ('Проверката отказа новите данни:\n%(reasons)s', NO, '**Не.**', ASK),
    STOPPED: ('Обновяването спря, преди да свърши:\n%(reasons)s\n\nТелефоните имат добра база, защото номерът на новата излиза последен.', NO, '**Не.**', ASK),
}
LINES_IN_HOLIDAYS = (MISSING, YES, '**Да, вероятно.** По празници и през ваканциите сайтът крие линиите, които не се движат.', NOTHING)

# Only plain Markdown: Gmail drops everything else.
TEXT = '''## 🚏 Спирките не са обновени

Приложението продължава с версия **%(version)d** от %(day)s.

### 🔎 Защо

%(why)s

### %(sign)s Нормално ли е

%(normal)s

### 👉 Какво да направиш

%(do)s

---

[Виж пускането](%(run)s) · @zdravko-nestorov'''


def tell(kind, reasons, lines=()):
    """Leaves the failure for the last job of the workflow."""
    summary.output('failure', json.dumps({'kind': kind, 'reasons': list(reasons), 'lines': list(lines)}))


def tell_result(result):
    kind = LINES if result.verdict == gate.ONLY_LINES else SITE if result.broken else REFUSED
    tell(kind, result.reasons, result.missing_lines)


def in_order(number):
    """Numbers first, the ones with letters last: 58, 294, У1, У2, Х10."""
    return re.sub(r'\d', '', number), int(re.sub(r'\D', '', number) or 0)


def by_type(lines):
    groups = {}
    for line in lines:
        kind, _, number = line.partition(' ')
        groups.setdefault(NAMES.get(kind, kind), []).append(number)
    return '\n'.join('- **%s:** %s' % (name, ', '.join(sorted(numbers, key=in_order))) for name, numbers in groups.items())


def spaced(part):
    """Gmail shows almost no space after a list, so a list at the end of a part gets an empty line."""
    return part + '\n\n<br>' if re.match(r'(-|\d+\.) ', part.splitlines()[-1]) else part


def text(left, release, today, run):
    try:
        found = json.loads(left)
        case = CASES[found['kind']]
        reasons, lines = found['reasons'], found['lines']
        if found['kind'] == LINES and any(start <= (today.month, today.day) <= end for start, end in HOLIDAYS):
            case = LINES_IN_HOLIDAYS
    except (ValueError, KeyError, TypeError):
        case, reasons, lines = CASES[REFUSED], ['the run left no reason'], []
    # The reasons are English texts of the scripts. As code nothing in them can become a link or a mention.
    facts = {'reasons': '\n'.join('- `%s`' % ' '.join(reason.replace('`', ' ').split())[:200] for reason in reasons[:5]), 'lines': by_type(lines), 'count': len(lines), 'limit': gate.MAX_LINES_REMOVED,
             'run': run, 'next': releases.show(today + datetime.timedelta(days=(releases.TUESDAY - today.weekday() - 1) % 7 + 1))}
    why, sign, normal, do = case
    return TEXT % {'version': release.number, 'day': releases.show(release.day), 'why': spaced(why % facts), 'sign': sign, 'normal': normal, 'do': spaced(do % facts), 'run': run}


if __name__ == '__main__':
    print(text(os.environ.get('FAILURE'), releases.released('.'), releases.today(), os.environ['RUN']))
