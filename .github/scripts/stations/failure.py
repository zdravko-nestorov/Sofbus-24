#!/usr/bin/env python3
"""Writes why an update did not go out, in Bulgarian, for the owner. The workflow puts the text into one issue, and GitHub mails it.

It prints the text. FAILURE is what generate.py or publish.py left with tell(), RUN is the address of the run. A failure that left nothing gets the text for "refused", so there is always a text.
"""

import datetime
import json
import os

import gate
import releases
import summary

LINES, SITE, REFUSED, STOPPED = 'lines', 'site', 'refused', 'stopped'
# (month, day), both included: the time around Christmas, and the summer holidays of the schools.
HOLIDAYS = (((12, 20), (12, 31)), ((1, 1), (1, 10)), ((6, 15), (9, 14)))
NAMES = {'BUS': 'автобуси', 'TRAM': 'трамваи', 'TROLLEY': 'тролеи'}
UPDATES = 'https://github.com/zdravko-nestorov/Sofbus-24/actions/workflows/update-stations.yml'
BY_HAND = 'отвори [страницата на обновяването](%s), натисни "Run workflow" и избери `publish`' % UPDATES
ASK = 'Отвори Claude за Софбус 24 и му дай [това пускане](%(run)s).'

# kind: (why, is it normal, what to do)
CASES = {
    LINES: ('Липсват %(count)d линии, а границата е %(limit)d: %(lines)s.',
            'Не е сигурно. Сега няма празници или ваканция, а толкова линии рядко спират наведнъж.',
            'Виж дали линиите наистина са спрени. Ако са, ' + BY_HAND + ' с отметка на "The missing lines really stopped".'),
    SITE: ('Сайтът на градския транспорт не отговори или не даде използваеми данни: %(reasons)s.',
           'Да, случва се.',
           'Нищо, следващият опит е във вторник, %(next)s. Ако не искаш да чакаш, утре ' + BY_HAND + '.'),
    REFUSED: ('Проверката отказа новите данни: %(reasons)s.', 'Не.', ASK),
    STOPPED: ('Обновяването спря, преди да свърши: %(reasons)s. Телефоните имат добра база, защото номерът на новата излиза последен.', 'Не.', ASK),
}


LINES_IN_HOLIDAYS = (CASES[LINES][0], 'Да, вероятно. По празници и през ваканциите сайтът крие линиите, които не се движат.', 'Нищо, следващият опит е във вторник, %(next)s.')


def tell(kind, reasons, lines=()):
    """Leaves the failure for the last job of the workflow."""
    summary.output('failure', json.dumps({'kind': kind, 'reasons': list(reasons), 'lines': list(lines)}))


def tell_result(result):
    kind = LINES if result.verdict == gate.ONLY_LINES else SITE if result.broken else REFUSED
    tell(kind, result.reasons, result.missing_lines)


def by_type(lines):
    """BUS 58, BUS 68, TRAM 21 -> автобуси 58, 68; трамваи 21"""
    groups = {}
    for line in lines:
        kind, _, number = line.partition(' ')
        groups.setdefault(NAMES.get(kind, kind), []).append(number)
    return '; '.join('%s %s' % (name, ', '.join(numbers)) for name, numbers in groups.items())


def text(left, release, today, run):
    try:
        found = json.loads(left)
        why, normal, do = CASES[found['kind']]
        reasons, lines = found['reasons'], found['lines']
        if found['kind'] == LINES and any(start <= (today.month, today.day) <= end for start, end in HOLIDAYS):
            why, normal, do = LINES_IN_HOLIDAYS
    except (ValueError, KeyError, TypeError):
        (why, normal, do), reasons, lines = CASES[REFUSED], ['the run left no reason'], []
    # The reasons are English texts of the scripts. As code nothing in them can become a link or a mention.
    facts = {'reasons': '`%s`' % ' '.join('; '.join(reasons).replace('`', ' ').split())[:600], 'lines': by_type(lines), 'count': len(lines), 'limit': gate.MAX_LINES_REMOVED, 'run': run,
             'next': releases.show(today + datetime.timedelta(days=(releases.TUESDAY - today.weekday() - 1) % 7 + 1))}
    parts = (('Какво стана', 'Спирките не са обновени. Приложението продължава с версия %d от %s.' % (release.number, releases.show(release.day))),
             ('Защо', why % facts), ('Нормално ли е', normal), ('Какво да направиш', do % facts))
    return '@zdravko-nestorov\n\n' + '\n\n'.join('**%s**: %s' % part for part in parts)


if __name__ == '__main__':
    print(text(os.environ.get('FAILURE'), releases.released('.'), releases.today(), os.environ['RUN']))
