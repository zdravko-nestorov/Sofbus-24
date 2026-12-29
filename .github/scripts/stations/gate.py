#!/usr/bin/env python3
"""Compare a new sofbus24.db with the published one and decide if it may go out.

Usage: gate.py OLD.db NEW.db

Exit codes:
  0   good, and the data changed
  10  good, but nothing the app shows has changed
  1   refused, the reasons are printed

The last line of the output is for scripts: RESULT and a JSON object. Its verdict is "good", "no-change", "refused" or "refused-only-lines". The last one means that too many lines are missing and nothing else is wrong, see LINE LIMIT.

Row order in the tables and the autoincrement ids are ignored. The order of the stops inside one route is data, so it counts. The *_SKGT_* columns are not read by the app, so a change only there is "no real change".

The limits come from all databases published between 22.09.2024 and 19.12.2026. The number after "history" is the largest step seen there. If a real change is bigger than a limit, change the limit here.
"""

import collections
import dataclasses
import json
import os
import re
import sqlite3
import sys

GOOD, NO_CHANGE, REFUSED, ONLY_LINES = 'good', 'no-change', 'refused', 'refused-only-lines'
EXIT_CODES = {GOOD: 0, NO_CHANGE: 10, REFUSED: 1, ONLY_LINES: 1}

BUS, TRAM, METRO, TROLLEYBUS, NIGHT_BUS = 1, 2, 3, 4, 5
LINE_TYPES = {BUS: 'BUS', TRAM: 'TRAM', METRO: 'METRO', TROLLEYBUS: 'TROLLEYBUS', NIGHT_BUS: 'NIGHT BUS'}

MAX_STOPS_REMOVED = 80       # history 47, without the stops that only a missing line had
MAX_STOPS_ADDED = 110        # history 56
MAX_STOPS_RENAMED = 300      # history 151, and 871 once (14.01.2025, a clean-up of the names)
MAX_LINES_ADDED = 20         # history 14
MAX_LINKS_CHANGE = 6.0       # percent, history 2.6, only the lines that are in both databases (without 04.08.2025, when the generator began to store both directions)
MAX_LINES_HALVED = 3         # history 1

# Types that lose more lines than this are refused every time, like a lost metro line. A real change of this size waits for the owner, who then changes the limit here.
MAX_TYPE_LOSS = {TRAM: 4, TROLLEYBUS: 2, NIGHT_BUS: 0, METRO: 0}  # history 2, 1, 0, 0

# LINE LIMIT, for all types together. Only this one can be accepted by hand, see allowed(). There is no own limit for buses, because this one is always reached first.
MAX_LINES_REMOVED = 10       # history 10

# Floors, so that many small losses in a row cannot add up unseen.
MIN_STOPS = 2500             # history 2717
MIN_LINES = 110              # history 124
MIN_LINKS = 11500            # history 12666, since both directions are stored (08.2025)

# All stops since 2024 are inside 42.480-42.854 and 23.078-23.607.
LAT_RANGE = (42.40, 42.95)
LON_RANGE = (23.00, 23.70)


class Broken(Exception):
    """The file is not a usable database."""


@dataclasses.dataclass
class Result:
    verdict: str
    reasons: list
    counts: list = dataclasses.field(default_factory=list)    # (name, old number, new number)
    changes: dict = dataclasses.field(default_factory=dict)   # name -> labels
    missing_lines: list = dataclasses.field(default_factory=list)
    broken: bool = False    # no database to judge: the site, the generator or a file does not work


def load(path):
    """Read a database into plain Python values."""
    if not os.path.isfile(path):
        raise Broken('the file does not exist')
    size = os.path.getsize(path)
    db = sqlite3.connect('file:%s?mode=ro' % path, uri=True)
    try:
        pages = db.execute('PRAGMA page_count').fetchone()[0]
        page_size = db.execute('PRAGMA page_size').fetchone()[0]
        if size == 0 or pages * page_size != size:
            raise Broken('the file has %d bytes, its header says %d' % (size, pages * page_size))
        check = db.execute('PRAGMA integrity_check').fetchall()
        if check != [('ok',)]:
            raise Broken('integrity_check: %s' % check[0][0].replace('\n', ' '))
        return {
            'schema': sorted(row[0] for row in db.execute('SELECT sql FROM sqlite_master WHERE sql IS NOT NULL')),
            'stops': db.execute('SELECT PK_STAT_ID, STAT_NUMBER, STAT_TYPE, STAT_NAME, STAT_LATITUDE, STAT_LONGITUDE FROM SOF_STAT').fetchall(),
            'lines': db.execute('SELECT PK_VEHI_ID, VEHI_NUMBER, VEHI_TYPE, VEHI_DIRECTION, VEHI_SKGT_TYPE FROM SOF_VEHI').fetchall(),
            'links': db.execute('SELECT FK_VEST_VEHI_ID, FK_VEST_STAT_ID, VEST_DIRECTION FROM SOF_VEST ORDER BY PK_VEST_ID').fetchall(),
        }
    except sqlite3.Error as error:
        raise Broken('sqlite: %s' % error)
    finally:
        db.close()


def digest(raw):
    """Replace the autoincrement ids with the stop and line numbers the app shows."""
    stop_key = {row[0]: (row[1], row[2]) for row in raw['stops']}
    line_key = {row[0]: (row[1], row[2]) for row in raw['lines']}
    routes = collections.defaultdict(list)
    links = collections.Counter()
    lines_at = collections.defaultdict(set)
    orphans = 0
    for line_id, stop_id, direction in raw['links']:
        if line_id not in line_key or stop_id not in stop_key:
            orphans += 1
            continue
        line, stop = line_key[line_id], stop_key[stop_id]
        routes[line, direction].append(stop)
        links[line] += 1
        lines_at[stop].add(line)
    return {
        'stops': {(row[1], row[2]): row[3:] for row in raw['stops']},
        'lines': {(row[1], row[2]): row[3] for row in raw['lines']},
        'type_of': {(row[1], row[2]): row[4] for row in raw['lines']},
        'types': collections.Counter(row[4] for row in raw['lines']),
        'routes': dict(routes),
        'links': links,
        'lines_at': dict(lines_at),
        'orphans': orphans,
        'doubles': len(raw['stops']) + len(raw['lines']) - len(set(stop_key.values())) - len(set(line_key.values())),
    }


def label(key):
    """The type and number of a line or stop. They come from a web site and end up on public pages, so only harmless characters stay."""
    return re.sub(r'[^\w .,()/&+-]', ' ', '%s %s' % (key[1], key[0]))


def labels(keys):
    return [label(key) for key in sorted(keys, key=lambda k: (k[1], str(k[0])))]


def listing(names, limit=20):
    more = ' and %d more' % (len(names) - limit) if limit and len(names) > limit else ''
    return ', '.join(names[:limit]) + more


def outside_sofia(place):
    try:
        lat, lon = float(place[1]), float(place[2])
    except (TypeError, ValueError):
        return True
    return not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1])


def measure(old, new):
    """All the differences the rules below look at."""
    both_stops = old['stops'].keys() & new['stops'].keys()
    both_lines = old['lines'].keys() & new['lines'].keys()
    lines_removed = old['lines'].keys() - new['lines'].keys()
    stops_removed = old['stops'].keys() - new['stops'].keys()
    # A missing line takes its stops with it. That is no second fault, so the limits look only at the rest.
    gone_with_line = {k for k in stops_removed if k in old['lines_at'] and old['lines_at'][k] <= lines_removed}
    old_links, new_links = (sum(data['links'][k] for k in both_lines) for data in (old, new))
    return {
        'stops_removed': stops_removed,
        'stops_lost': stops_removed - gone_with_line,
        'stops_added': new['stops'].keys() - old['stops'].keys(),
        'stops_renamed': {k for k in both_stops if old['stops'][k][0] != new['stops'][k][0]},
        'stops_moved': {k for k in both_stops if old['stops'][k][1:] != new['stops'][k][1:]},
        'lines_removed': lines_removed,
        'lines_added': new['lines'].keys() - old['lines'].keys(),
        'lines_renamed': {k for k in both_lines if old['lines'][k] != new['lines'][k]},
        'lines_rerouted': {k for k in both_lines if route_of(old, k) != route_of(new, k)},
        'lines_halved': {k for k in both_lines if old['links'][k] >= 10 and 0 < new['links'][k] < old['links'][k] / 2},
        'type_loss': collections.Counter(old['type_of'][k] for k in lines_removed),
        'links_change': 100.0 * (new_links - old_links) / old_links if old_links else 0.0,
    }


def route_of(data, key):
    return {direction: stops for (line, direction), stops in data['routes'].items() if line == key}


def over(count, highest, text):
    return ['%s: %d, the limit is %d' % (text, count, highest)] if count > highest else []


def damage(new):
    """What is wrong with one database, without a look at the one before it."""
    if not new['stops'] and not new['lines']:
        return ['the database is empty: the site did not answer, or it answered without data']
    reasons = []
    for name, count, lowest in (('stops', len(new['stops']), MIN_STOPS), ('lines', len(new['lines']), MIN_LINES),
                                ('line stops', sum(new['links'].values()), MIN_LINKS)):
        if count < lowest:
            reasons.append('too few %s: %d, the lowest allowed is %d' % (name, count, lowest))
    for number, name in LINE_TYPES.items():
        if not new['types'][number]:
            reasons.append('all %s lines are missing' % name)
    unknown = set(new['types']) - set(LINE_TYPES)
    if unknown:
        reasons.append('unknown line type: %s' % sorted(unknown))
    empty = {k for k in new['lines'] if not new['links'][k]}
    if empty:
        reasons.append('lines without stops: %s' % listing(labels(empty)))
    nameless = {k for k, name in new['lines'].items() if name.strip() in ('', 'null')}
    if nameless:
        reasons.append('lines without a direction name: %s' % listing(labels(nameless)))
    outside = {k for k, place in new['stops'].items() if outside_sofia(place)}
    if outside:
        reasons.append('stops without coordinates or outside Sofia: %s' % listing(labels(outside)))
    if new['orphans']:
        reasons.append('%d line stops point to a missing line or stop' % new['orphans'])
    if new['doubles']:
        reasons.append('%d stops or lines are in the database twice' % new['doubles'])
    return reasons


def repeated(old, new):
    """The site joins two parts of a route and gives the stop between them twice. The generator drops the second one. Versions 161 and 162 have it, so the same routes again are no fault: nothing new would go out."""
    if old['routes'] == new['routes']:
        return []
    lines = {line for (line, _), stops in new['routes'].items() if any(first == second for first, second in zip(stops, stops[1:]))}
    return ['lines with the same stop twice in a row: %s' % listing(labels(lines))] if lines else []


def jumps(m):
    """Differences that are too large for one update. The number of all missing lines has its own rule below."""
    reasons = (over(len(m['stops_lost']), MAX_STOPS_REMOVED, 'stops removed')
               + over(len(m['stops_added']), MAX_STOPS_ADDED, 'stops added')
               + over(len(m['stops_renamed']), MAX_STOPS_RENAMED, 'stops with another name')
               + over(len(m['lines_added']), MAX_LINES_ADDED, 'lines added')
               + over(len(m['lines_halved']), MAX_LINES_HALVED, 'lines that lost more than half of their stops')
               + sum((over(m['type_loss'][number], highest, '%s lines lost' % LINE_TYPES[number]) for number, highest in MAX_TYPE_LOSS.items()), []))
    if abs(m['links_change']) > MAX_LINKS_CHANGE:
        reasons.append('line stops changed by %+.1f%%, the limit is %.1f%%' % (m['links_change'], MAX_LINKS_CHANGE))
    return reasons


def too_many_lines_missing(m):
    return over(len(m['lines_removed']), MAX_LINES_REMOVED, 'lines removed')


CHANGES = (('lines_removed', 'lines removed'), ('lines_added', 'lines added'),
           ('lines_renamed', 'lines with another direction name'), ('lines_rerouted', 'lines with other stops'),
           ('stops_removed', 'stops removed'), ('stops_added', 'stops added'),
           ('stops_renamed', 'stops with another name'), ('stops_moved', 'stops with other coordinates'))


def compare(old_path, new_path, limits=True):
    """limits=False only checks that the new database is whole. Use it for a database that was published before: version 162 has a stop twice in a row, and it must stay possible to restore it."""
    raw = {}
    for name, path in (('current', old_path), ('new', new_path)):
        try:
            raw[name] = load(path)
        except Broken as error:
            return Result(REFUSED, ['the %s database is broken: %s' % (name, error)], broken=True)
    if raw['current']['schema'] != raw['new']['schema']:
        return Result(REFUSED, ['the tables or columns are not the same as in the current database'])

    old, new = digest(raw['current']), digest(raw['new'])
    m = measure(old, new)
    counts = [('stops', len(old['stops']), len(new['stops'])), ('lines', len(old['lines']), len(new['lines']))]
    counts += [('  ' + name.lower(), old['types'][number], new['types'][number]) for number, name in LINE_TYPES.items()]
    counts += [('line stops', sum(old['links'].values()), sum(new['links'].values()))]
    result = Result(GOOD, [], counts, {text: labels(m[key]) for key, text in CHANGES}, labels(m['lines_removed']))

    hard = damage(new)
    lines = []
    if limits and new['stops'] and new['lines']:
        hard += repeated(old, new) + jumps(m)
        lines = too_many_lines_missing(m)
    result.reasons = hard + lines
    result.broken = not new['stops'] and not new['lines']
    if hard:
        result.verdict = REFUSED
    elif lines:
        result.verdict = ONLY_LINES
    elif all(old[part] == new[part] for part in ('stops', 'lines', 'routes')):
        result.verdict = NO_CHANGE
    return result


def allowed(result):
    """May it go out? LINES_STOPPED is the check mark of a start by hand: the owner looked, and the missing lines really stopped. It opens only the line limit."""
    return result.verdict in (GOOD, NO_CHANGE) or result.verdict == ONLY_LINES and os.environ.get('LINES_STOPPED') == 'true'


def report(result):
    """The result as text. All missing lines are in it, long lists of other things are cut."""
    text = ['%-12s%6d -> %6d' % count for count in result.counts]
    for name, names in result.changes.items():
        text.append('%s: %d%s' % (name, len(names), ' (%s)' % listing(names, None if name.startswith('lines ') else 20) if names else ''))
    text.append({GOOD: 'GOOD, CHANGED', NO_CHANGE: 'GOOD, NO REAL CHANGE'}.get(result.verdict, 'REFUSED'))
    text += ['- ' + reason for reason in result.reasons]
    return '\n'.join(text)


def facts(result):
    """The result as (name, value) rows, for a table. The lists of lines and stops that came or went are complete."""
    rows = [(name.strip(), '%d -> %d' % (old, new)) for name, old, new in result.counts if not name.startswith(' ')]
    for name, names in result.changes.items():
        full = name.endswith(('removed', 'added'))
        rows.append((name, '%d%s' % (len(names), ': ' + listing(names, None) if full and names else '')))
    return rows


def main(old_path, new_path):
    result = compare(old_path, new_path)
    print(report(result))
    print('RESULT ' + json.dumps({'verdict': result.verdict, 'missing_lines': result.missing_lines}, ensure_ascii=False))
    return EXIT_CODES[result.verdict]


if __name__ == '__main__':
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1], sys.argv[2]))
