"""Runs generate.py with a false java, which puts prepared databases in the place of the generator's."""

import os
import unittest
from unittest import mock

import generate
import releases
from kit_for_tests import NEW, Server, changed, database, day, published, run, without_lines

EMPTY = ('DELETE FROM SOF_STAT', 'DELETE FROM SOF_VEHI', 'DELETE FROM SOF_VEST')

# The working folder is HoloDesign-ver.3/Database, like for the real one. $FAKE has 1.db for the first try and 2.db for the second.
JAVA = '''#!/bin/sh
echo "$@" >> "$FAKE/calls"
try=$(wc -l < "$FAKE/calls" | tr -d ' ')
test -d log || exit 9
echo "log of try $try"
if [ -f "$FAKE/$try.db" ]; then
  cp "$FAKE/$try.db" database/api/sofbus24.db
  [ -f "$FAKE/no-copy" ] || cp "$FAKE/$try.db" ../ConfigData/Databases/sofbus24.db
  echo "Information $try" > info/api/Information.txt
  echo "Metro $try" > ../MetroSchedule/properties/metro_coordinates.properties
else
  exit 3
fi
'''


class Generate(unittest.TestCase):

    def setUp(self):
        self.server = Server()
        self.fake = self.server.folder
        self.out = self.fake / 'out'
        self.page = self.fake / 'page'
        self.command('java', JAVA)
        self.command('javac', '#!/bin/sh\necho "$@" > "$FAKE/compiled"\n')

    def command(self, name, text):
        path = self.fake / 'bin' / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def start(self, *databases, mode='test'):
        for number, content in enumerate(databases, 1):
            if content is not None:
                (self.fake / ('%d.db' % number)).write_bytes(content)
        before = os.getcwd()
        os.chdir(self.server.checkout())
        self.addCleanup(os.chdir, before)
        env = dict(FAKE=str(self.fake), PATH='%s:%s' % (self.fake / 'bin', os.environ['PATH']), MODE=mode, GITHUB_STEP_SUMMARY=str(self.page))
        with mock.patch.dict(os.environ, env), mock.patch('generate.PAUSE', 0), mock.patch('builtins.print'), mock.patch('calendar_rules.today', lambda: day('2027-01-08')):
            return generate.main(str(self.out))

    def tries(self):
        return len((self.fake / 'calls').read_text().splitlines())

    def made(self):
        return (self.out / 'sofbus24.db').read_bytes()

    def test_good(self):
        self.assertEqual(0, self.start(changed()))
        self.assertEqual((1, True), (self.tries(), self.made() == changed()))
        self.assertEqual(['Information 1\n', 'Metro 1\n', '2027-01-08', 'log of try 1\n'],
                         [(self.out / name).read_text() for name in ('Information.txt', 'metro_coordinates.properties', 'day.txt', 'generator-1.log')])
        self.assertIn('GOOD, CHANGED', (self.out / 'gate.txt').read_text())
        self.assertRegex(self.page.read_text(), r'\A## Test: a real run would publish this database, all checks passed\n(.*\n)*\| Ask the transport site, try 1 \| done \| \d+\.\d s \|')
        self.assertIn('-encoding windows-1251', (self.fake / 'compiled').read_text())
        self.assertIn('-Dsqlite.purejava=true', (self.fake / 'calls').read_text())

    def test_nothing_changed(self):
        self.assertEqual(0, self.start(published(NEW)))
        self.assertIn('## Test: a real run would publish nothing, because nothing changed\n', self.page.read_text())

    def test_the_site_did_not_answer(self):
        empty = database(published(NEW), *EMPTY).read_bytes()
        self.assertEqual(1, self.start(empty, empty))
        self.assertEqual(2, self.tries())
        self.assertIn('## Test: something is broken: the database is empty', self.page.read_text())
        self.assertIn('| Reason | the database is empty: the site did not answer', self.page.read_text())

    def test_the_second_try_helps(self):
        self.assertEqual(0, self.start(database(published(NEW), *EMPTY).read_bytes(), changed()))
        self.assertEqual((2, True), (self.tries(), self.made() == changed()))

    def test_missing_lines(self):
        """A clear answer, so a test is green. For a publish the next job decides."""
        twelve = changed('X', *without_lines(12))
        self.assertEqual(0, self.start(twelve))
        self.assertIn('## Test: a real run would refuse this database: lines removed: 12, the limit is 10. When the same lines', self.page.read_text())
        self.assertIn('| Reason | lines removed: 12, the limit is 10 |', self.page.read_text())
        self.assertEqual(1, self.tries())
        self.setUp()
        self.assertEqual(0, self.start(twelve, mode='publish'))
        self.assertEqual(twelve, self.made())
        self.assertIn('## New database: REFUSED\n', self.page.read_text())

    def test_bad_data_is_red_only_for_a_publish(self):
        bad = database(published(NEW), 'DELETE FROM SOF_VEST').read_bytes()
        self.assertEqual(1, self.start(bad, bad, mode='publish'))
        self.setUp()
        self.assertEqual(0, self.start(bad, bad))
        self.assertIn('## Test: a real run would refuse this database: too few line stops', self.page.read_text())

    def test_a_broken_database_is_red(self):
        for mode in ('test', 'publish'):
            self.assertEqual(1, self.start(b'no database', b'no database', mode=mode))
            self.setUp()

    def test_the_first_line_names_the_calendar(self):
        good = generate.gate.Result(generate.gate.GOOD, [])
        self.assertNotIn('Today', generate.real_run(good, day('2027-01-08')))
        self.assertIn('Today it would not start at all: not allowed, holidays', generate.real_run(good, day('2026-12-28')))

    def test_the_generator_stops(self):
        self.assertEqual(1, self.start())
        self.assertIn('the generator stopped with exit code 3', self.page.read_text())

    def test_the_generator_does_not_end(self):
        self.command('java', '#!/bin/sh\nexec sleep 20\n')
        with mock.patch('generate.SECONDS', 0.2):
            self.assertEqual(1, self.start())
        self.assertIn('the generator did not finish', self.page.read_text())

    def test_the_two_copies_differ(self):
        (self.fake / 'no-copy').write_text('')
        self.assertEqual(1, self.start(changed(), changed()))
        self.assertIn('the generator did not copy the new database to ConfigData', self.page.read_text())

    def test_it_does_not_compile(self):
        self.command('javac', '#!/bin/sh\necho "some error" >&2\nexit 1\n')
        self.assertEqual(1, self.start(changed()))
        self.assertIn('the generator does not compile: some error', self.page.read_text())

    def test_an_unfinished_database_is_not_the_old_one(self):
        """The database in the repository has no number yet, so the gate looks at version 162."""
        seed = self.server.checkout()
        (seed / releases.DATABASE).write_bytes(changed('X', *without_lines(8)))
        run(seed, 'git', 'commit', '-qam', 'only the database')
        run(seed, 'git', 'push', '-q')
        self.assertEqual(0, self.start(changed('X', *without_lines(12))))
        self.assertIn('lines removed: 12, the limit is 10', self.page.read_text())


if __name__ == '__main__':
    unittest.main()
