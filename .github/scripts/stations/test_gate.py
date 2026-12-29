"""Every test starts from two published databases, 161 and 162, and looks at the reason too, not only at "refused"."""

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest import mock

import gate
from kit_for_tests import HERE, HOLIDAY_LINES, HOLIDAYS, NEW, NO_LOOSE_LINKS, NO_STOP_TWICE, OLD, database, made, published, without_lines

LINE_94 = "(SELECT PK_VEHI_ID FROM SOF_VEHI WHERE VEHI_NUMBER = '94' AND VEHI_TYPE = 'BUS')"


def other_ids(path):
    """The same data with other ids and another order of the rows."""
    db = sqlite3.connect(path)
    for table, key, link in (('SOF_STAT', 'PK_STAT_ID', 'FK_VEST_STAT_ID'), ('SOF_VEHI', 'PK_VEHI_ID', 'FK_VEST_VEHI_ID')):
        top = db.execute('SELECT max(%s) + 1 FROM %s' % (key, table)).fetchone()[0]
        db.execute('UPDATE %s SET %s = -(%d - %s)' % (table, key, top, key))
        db.execute('UPDATE %s SET %s = -%s' % (table, key, key))
        db.execute('UPDATE SOF_VEST SET %s = %d - %s' % (link, top, link))
    db.execute('UPDATE SOF_STAT SET STAT_SKGT_ID = STAT_SKGT_ID + 7')
    db.commit()
    db.close()


class Gate(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.old, cls.new = database(published(OLD)), database(made())

    def compare(self, *statements):
        return gate.compare(self.old, database(made(), *statements))

    def refused(self, reason, *statements, verdict=gate.REFUSED):
        result = self.compare(*statements)
        self.assertEqual(verdict, result.verdict, result.reasons)
        self.assertTrue(any(found.startswith(reason) for found in result.reasons), '%s is not in %s' % (reason, result.reasons))
        return result

    def damaged(self, change, reason):
        path = database(made())
        change(path)
        result = gate.compare(self.old, path)
        self.assertEqual(gate.REFUSED, result.verdict)
        self.assertRegex(' '.join(result.reasons), reason)


class GoodData(Gate):

    def test_the_real_update(self):
        result = self.compare()
        self.assertEqual((gate.GOOD, [], ['BUS 40']), (result.verdict, result.reasons, result.missing_lines))

    def test_nothing_changed(self):
        same = database(published(OLD))
        self.assertEqual(gate.NO_CHANGE, gate.compare(self.old, same).verdict)
        other_ids(same)
        self.assertNotEqual(self.old.read_bytes(), same.read_bytes())
        self.assertEqual(gate.NO_CHANGE, gate.compare(self.old, same).verdict)

    def test_the_command(self):
        def command(old, new):
            done = subprocess.run([sys.executable, '-B', str(HERE / 'gate.py'), str(old), str(new)], capture_output=True, encoding='utf-8', env={**os.environ, 'PYTHONUTF8': '1'})
            self.assertEqual('', done.stderr)
            result = json.loads(done.stdout.splitlines()[-1].removeprefix('RESULT '))
            return done.returncode, result['verdict'], len(result['missing_lines'])

        self.assertEqual((0, 'good', 1), command(self.old, self.new))
        self.assertEqual((10, 'no-change', 0), command(self.new, self.new))
        self.assertEqual((1, 'refused-only-lines', 13), command(self.old, database(made(), *without_lines(12))))
        self.assertEqual((1, 'refused', 0), command(self.old, database(b'')))


class SameStopTwice(Gate):

    def test_the_published_version_162_has_it(self):
        result = gate.compare(self.old, database(published(NEW)))
        self.assertEqual((gate.REFUSED, ['lines with the same stop twice in a row: BUS 63, BUS 69']), (result.verdict, result.reasons))

    def test_it_can_still_be_restored(self):
        self.assertEqual([], gate.compare(self.old, database(published(NEW)), limits=False).reasons)

    def test_the_same_database_again_is_no_change(self):
        """The checks of the app compare the database inside the app with itself."""
        path = database(published(NEW))
        self.assertEqual((gate.NO_CHANGE, []), (gate.compare(path, path).verdict, gate.compare(path, path).reasons))

    def test_the_same_stop_later_in_the_route_is_fine(self):
        self.assertEqual([], gate.repeated({'routes': {}}, {'routes': {(('1', 'BUS'), 1): ['a', 'b', 'a'], (('1', 'BUS'), 2): ['a']}}))


class MissingLines(Gate):
    """Bus 40 is missing in the real update already, so it counts too."""

    def test_ten_are_allowed_eleven_are_not(self):
        result = self.compare(*without_lines(9))
        self.assertEqual((gate.GOOD, 10), (result.verdict, len(result.missing_lines)))
        result = self.compare(*without_lines(10))
        self.assertEqual((gate.ONLY_LINES, ['lines removed: 11, the limit is 10']), (result.verdict, result.reasons))
        self.assertEqual(11, len(result.missing_lines))

    def test_all_of_them_are_listed(self):
        result = self.compare(*without_lines(25))
        line = next(line for line in gate.report(result).splitlines() if line.startswith('lines removed'))
        self.assertEqual(26, len(result.missing_lines))
        self.assertEqual('lines removed: 26 (%s)' % ', '.join(result.missing_lines), line)
        self.assertIn(('lines removed', '26: ' + ', '.join(result.missing_lines)), gate.facts(result))

    def test_the_limits_of_a_type(self):
        self.assertEqual(gate.GOOD, self.compare(*without_lines(4, gate.TRAM)).verdict)
        self.refused('TRAM lines lost: 5, the limit is 4', *without_lines(5, gate.TRAM))
        self.assertEqual(gate.GOOD, self.compare(*without_lines(2, gate.TROLLEYBUS)).verdict)
        self.refused('TROLLEYBUS lines lost: 3, the limit is 2', *without_lines(3, gate.TROLLEYBUS))
        self.refused('NIGHT BUS lines lost: 1, the limit is 0', *without_lines(1, gate.NIGHT_BUS))

    def test_a_type_over_its_limit_is_a_hard_refusal(self):
        """Also when the number of all lines is over its limit too."""
        result = self.refused('NIGHT BUS lines lost: 1, the limit is 0', *without_lines(1, gate.NIGHT_BUS), *without_lines(12))
        self.assertIn('lines removed: 14, the limit is 10', result.reasons)

    def test_a_metro_line_or_a_whole_type_is_always_refused(self):
        self.refused('METRO lines lost: 1, the limit is 0', *without_lines(1, gate.METRO))
        self.refused('METRO lines lost: 1, the limit is 0', *without_lines(1, gate.METRO), *without_lines(12))
        for kind, name in gate.LINE_TYPES.items():
            self.refused('all %s lines are missing' % name, *without_lines(200, kind))

    def test_another_fault_next_to_the_missing_lines(self):
        result = self.refused('lines without stops: BUS 94', *without_lines(12), 'DELETE FROM SOF_VEST WHERE FK_VEST_VEHI_ID = ' + LINE_94)
        self.assertIn('lines removed: 13, the limit is 10', result.reasons)

    def test_their_stops_are_no_second_fault(self):
        """Twelve lines with many stops of their own go, together with these stops. That is more than both limits for stops, and still only the lines count. The three largest lines stay, without them the database is under the lowest limits."""
        data = gate.digest(gate.load(self.new))
        own = {}
        for stop, lines in data['lines_at'].items():
            if len(lines) == 1:
                own.setdefault(min(lines), []).append(stop)
        buses = [line for line in own if data['type_of'][line] == gate.BUS]
        gone = sorted(buses, key=lambda line: len(own[line]), reverse=True)[3:15]
        statements = ["DELETE FROM SOF_VEHI WHERE VEHI_NUMBER = '%s' AND VEHI_TYPE = '%s'" % line for line in gone]
        statements += ["DELETE FROM SOF_STAT WHERE STAT_NUMBER = '%s' AND STAT_TYPE = '%s'" % stop for line in gone for stop in own[line]]
        result = gate.compare(self.new, database(made(), *statements, NO_LOOSE_LINKS))
        self.assertGreater(len(result.changes['stops removed']), gate.MAX_STOPS_REMOVED)
        name, before, after = result.counts[-1]
        self.assertGreater(100 * (before - after) / before, gate.MAX_LINKS_CHANGE)
        self.assertEqual((gate.ONLY_LINES, ['lines removed: 12, the limit is 10']), (result.verdict, result.reasons))

    def test_the_lowest_limits_stay(self):
        self.refused('too few lines: 104, the lowest allowed is 110', *without_lines(36))

    def test_the_holidays(self):
        if not HOLIDAYS.exists():
            self.skipTest('the holiday database is a local file, it is not in the repository')
        result = gate.compare(self.new, database(HOLIDAYS.read_bytes(), NO_STOP_TWICE))
        self.assertEqual((gate.ONLY_LINES, ['lines removed: 12, the limit is 10']), (result.verdict, result.reasons))
        self.assertEqual(HOLIDAY_LINES, result.missing_lines)


class ByHand(unittest.TestCase):

    def test_the_check_mark_opens_only_the_line_limit(self):
        for mark, opens in (('true', True), ('false', False), ('', False), ('True', False), (None, False)):
            with mock.patch.dict(os.environ, {} if mark is None else {'LINES_STOPPED': mark}):
                got = {verdict: gate.allowed(gate.Result(verdict, [])) for verdict in gate.EXIT_CODES}
            self.assertEqual({gate.GOOD: True, gate.NO_CHANGE: True, gate.REFUSED: False, gate.ONLY_LINES: opens}, got, mark)


class BrokenFile(Gate):

    def test_files(self):
        size = len(made())
        for wrong in (size // 2, size - 4096, size - 100, 0):
            self.damaged(lambda path: os.truncate(path, wrong), '^the new database is broken: (the file has %d bytes|sqlite: database disk image is malformed)' % wrong)
        result = gate.compare(self.old, self.old.with_name('missing.db'))
        self.assertEqual((gate.REFUSED, ['the new database is broken: the file does not exist']), (result.verdict, result.reasons))

    def test_one_page_overwritten(self):
        def change(path):
            with open(path, 'r+b') as file:
                file.seek(4096 * 100)
                file.write(b'\xff' * 4096)
        self.damaged(change, '^the new database is broken: (integrity_check|sqlite)')

    def test_one_column_missing(self):
        self.refused('the tables or columns are not the same', 'ALTER TABLE SOF_STAT DROP COLUMN STAT_SKGT_CODE')


class BrokenData(Gate):

    def test_the_site_did_not_answer(self):
        result = self.refused('the database is empty: the site did not answer', 'DELETE FROM SOF_STAT', 'DELETE FROM SOF_VEHI', 'DELETE FROM SOF_VEST')
        self.assertEqual(1, len(result.reasons))

    def test_stops(self):
        self.refused('too few stops: 0', 'DELETE FROM SOF_STAT')
        self.refused('stops removed: ', 'DELETE FROM SOF_STAT WHERE PK_STAT_ID % 20 = 0', NO_LOOSE_LINKS)
        self.refused('stops with another name: 28', "UPDATE SOF_STAT SET STAT_NAME = '????'")
        self.refused('stops without coordinates or outside Sofia: BTT', "UPDATE SOF_STAT SET STAT_LATITUDE = '0', STAT_LONGITUDE = '0' WHERE PK_STAT_ID = 5")
        self.refused('stops without coordinates or outside Sofia: BTT', "UPDATE SOF_STAT SET STAT_LATITUDE = '' WHERE PK_STAT_ID = 5")

    def test_line_stops(self):
        result = self.compare('DELETE FROM SOF_STAT WHERE PK_STAT_ID = 5')
        self.assertRegex(' '.join(result.reasons), r'^\d+ line stops point to a missing line or stop$')
        self.refused('too few line stops: 0', 'DELETE FROM SOF_VEST')
        self.refused('line stops changed by -', 'DELETE FROM SOF_VEST WHERE PK_VEST_ID % 14 = 0')
        self.refused('lines that lost more than half of their stops: 5', 'DELETE FROM SOF_VEST WHERE PK_VEST_ID % 3 AND FK_VEST_VEHI_ID IN (SELECT PK_VEHI_ID FROM SOF_VEHI WHERE VEHI_SKGT_TYPE = 1 ORDER BY PK_VEHI_ID LIMIT 5)')

    def test_lines(self):
        self.refused('lines without stops: BUS 94', 'DELETE FROM SOF_VEST WHERE FK_VEST_VEHI_ID = ' + LINE_94)
        self.refused('lines without a direction name: ', "UPDATE SOF_VEHI SET VEHI_DIRECTION = 'null' WHERE PK_VEHI_ID = 5")
        self.refused('unknown line type: [9]', 'UPDATE SOF_VEHI SET VEHI_SKGT_TYPE = 9 WHERE PK_VEHI_ID = 5')
        self.refused('1 stops or lines are in the database twice', 'UPDATE SOF_VEHI SET VEHI_NUMBER = (SELECT VEHI_NUMBER FROM SOF_VEHI WHERE PK_VEHI_ID = 2) WHERE PK_VEHI_ID = 1')


class EarlierVersion(Gate):

    def test_only_the_database_itself_counts(self):
        path = database(made(), *without_lines(12))
        self.assertEqual(gate.ONLY_LINES, gate.compare(self.old, path).verdict)
        self.assertEqual(gate.GOOD, gate.compare(self.old, path, limits=False).verdict)
        path = database(made(), 'DELETE FROM SOF_VEST')
        self.assertEqual(gate.REFUSED, gate.compare(self.old, path, limits=False).verdict)


class Names(unittest.TestCase):

    def test_only_harmless_characters_stay(self):
        self.assertEqual('BUS 9А', gate.label(('9А', 'BUS')))
        self.assertNotRegex(gate.label(('1 --> <!-- @someone\n`#12` |', 'BUS')), '[^\\w .,()/&+-]')


if __name__ == '__main__':
    unittest.main()
