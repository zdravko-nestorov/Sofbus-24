"""Runs the publisher against a local server repository, with a local file as the public address."""

import hashlib
import inspect
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import gate
import issue
import plan
import publish
import releases
from kit_for_tests import COMMITS, NEW, NO_LOOSE_LINKS, TEMP, FakeGitHub, Server, changed, database, day, published, real_repo, run, without_lines
from releases import CONFIG, DATABASE, DATABASE_COPY, INFORMATION, METRO, Problem

FRIDAY, MONDAY, TUESDAY = '2027-01-08', '2027-01-11', '2027-01-12'
DATA_COMMIT = ('[08.01.2027] Update Vehicle and Stations (data)', 'github-actions[bot]', sorted(releases.DATA_FILES))
NUMBER_COMMIT = ('[08.01.2027] Update Vehicle and Stations', 'github-actions[bot]', [CONFIG])
NO_CONFIG = 'while read old new ref; do if git diff --name-only $old $new | grep -q configuration.xml; then echo "server is broken" >&2; exit 1; fi; done'


def sha(content):
    """Two databases are compared by their hash, or a failed test would print megabytes."""
    return hashlib.sha256(content).hexdigest()


class Publishing(unittest.TestCase):

    runs = 0

    def setUp(self):
        self.server = Server()
        self.github = FakeGitHub()
        self.page = self.server.folder / 'page'

    def folder(self, content, today):
        """What generate.py leaves for the publisher."""
        folder = pathlib.Path(tempfile.mkdtemp(dir=TEMP))
        (folder / 'sofbus24.db').write_bytes(content)
        (folder / 'Information.txt').write_text('Information of ' + today)
        (folder / 'metro_coordinates.properties').write_text('Metro of ' + today)
        (folder / 'day.txt').write_text(today)
        return folder

    def start(self, mode, today=FRIDAY, content=None, checkout=None, folder=None, event='workflow_dispatch', action=None, version=''):
        target = publish.Target(repo=str(checkout or self.server.checkout()), public=self.server.public.as_uri(), gap=0.2, limit=1.5, pause=0.05)
        # Every run commits one minute after the one before, on the day of the test.
        Publishing.runs += 1
        now = '%sT%02d:%02d:00+0200' % (today, 9 + self.runs // 60, self.runs % 60)
        env = dict(GIT_COMMITTER_DATE=now, GIT_AUTHOR_DATE=now, GITHUB_TOKEN='x', GITHUB_REPOSITORY='owner/repo', GITHUB_STEP_SUMMARY=str(self.page), EVENT=event, ACTION=mode if action is None else action, VERSION=str(version))
        with mock.patch.dict(os.environ, env), mock.patch('issue.github', lambda *_: self.github), \
                mock.patch('calendar_rules.today', lambda: day(today)), mock.patch('builtins.print'):
            return publish.main(mode, folder or (self.folder(content, today) if content else None), target)

    def data(self):
        return sha(self.server.file(DATABASE))

    def events(self):
        return [(event.kind, event.number) for event in issue.events(self.github, 7)]

    def before_the_number(self, action):
        """Does something while the publisher waits for the public address."""
        wait = publish.wait_for_public

        def wait_and_act(*args):
            wait(*args)
            patch.stop()
            action()
        patch = mock.patch('publish.wait_for_public', wait_and_act)
        patch.start()


class GoodUpdate(Publishing):

    def test_two_commits_the_number_last(self):
        new, seen = changed(), []
        self.before_the_number(lambda: seen.append((self.server.number(), self.server.file(DATABASE) == new, self.server.log())))
        checkout = self.server.checkout()
        (checkout / 'left-over.txt').write_text('not for the commit')
        self.assertEqual(0, self.start('publish', content=new, checkout=checkout))
        self.assertEqual([(162, True, [DATA_COMMIT])], seen)
        self.assertEqual([DATA_COMMIT, NUMBER_COMMIT], self.server.log())
        self.assertEqual(163, self.server.number())
        self.assertEqual([sha(new), sha(new)], [sha(self.server.file(path)) for path in (DATABASE, DATABASE_COPY)])
        self.assertEqual([b'Information of 2027-01-08', b'Metro of 2027-01-08'], [self.server.file(path) for path in (INFORMATION, METRO)])
        self.assertEqual([('published', 163)], self.events())
        self.assertIn('| lines | 140 -> 140 |', self.github.comments[0]['body'])
        self.assertRegex(self.page.read_text(), r'\| Push the number 163 \| done \| \d')

    def test_only_the_number_changes_in_the_file(self):
        for crlf in (False, True):
            self.server = Server(crlf)
            before = self.server.file(CONFIG)
            self.assertEqual(crlf, b'\r\n' in before)
            self.assertEqual(0, self.start('publish', content=changed()))
            self.assertEqual(before.replace(b'<NewSofbus24DBVersion>162<', b'<NewSofbus24DBVersion>163<'), self.server.file(CONFIG))

    def test_nothing_changed(self):
        self.assertEqual(0, self.start('publish', content=published(NEW)))
        self.assertEqual(([], 162, [('no-change', 162)]), (self.server.log(), self.server.number(), self.events()))

    def test_by_the_schedule(self):
        self.assertEqual(0, self.start('publish', content=changed(), event='schedule', action=''))
        self.assertEqual((163, [('published', 163)]), (self.server.number(), self.events()))


class NothingGoesOut(Publishing):

    def expect_nothing(self, code, text, **start):
        self.assertEqual(code, self.start('publish', **{'content': changed(), **start}))
        self.assertEqual(([], 162), (self.server.log(), self.server.number()))
        self.assertIn(text, self.page.read_text())

    def test_the_calendar_and_the_choice_count_here_too(self):
        self.expect_nothing(1, 'not allowed, holidays', today='2027-01-07')
        self.expect_nothing(1, 'not allowed, weekend', today='2027-01-09')
        self.expect_nothing(0, 'not allowed, holidays', today='2027-01-07', event='schedule', action='')
        self.expect_nothing(1, 'unknown choice', action='')
        self.expect_nothing(1, 'unknown choice', action='Publish ')
        self.expect_nothing(0, 'publishes nothing', action='test')

    def test_the_database_of_another_day(self):
        self.expect_nothing(1, 'the new database is from 07.01.2027', folder=self.folder(changed(), '2027-01-07'))

    def test_bad_data(self):
        self.expect_nothing(1, 'too few line stops: 0', content=database(published(NEW), 'DELETE FROM SOF_VEST').read_bytes())
        self.assertEqual([], self.events())

    def test_no_issue(self):
        self.github = FakeGitHub(author='somebody')
        self.expect_nothing(1, 'there is no open issue')

    def test_somebody_pushed_before(self):
        checkout = self.server.checkout()
        self.server.somebody_pushes()
        self.assertEqual(1, self.start('publish', content=changed(), checkout=checkout))
        self.assertEqual((['Something else'], 162), ([commit[0] for commit in self.server.log()], self.server.number()))
        self.assertIn('the push was refused, maybe somebody else pushed meanwhile. Nothing was overwritten', self.page.read_text())


class StoppedInTheMiddle(Publishing):

    def stop_after_the_data(self, content):
        self.server.hook('pre-receive', NO_CONFIG)
        self.assertEqual(1, self.start('publish', content=content))
        self.assertEqual(([DATA_COMMIT], 162, []), (self.server.log(), self.server.number(), self.events()))
        self.assertIn('server is broken', self.page.read_text())
        self.server.no_hook('pre-receive')

    def next_run(self, content, today=MONDAY):
        self.assertEqual(plan.PUBLISH, plan.decide('schedule', '', day(today), lambda: plan.read_state(self.server.checkout(), issue.events(self.github, 7))).mode)
        return self.start('publish', today, content, event='schedule', action='')

    def test_the_public_address_stays_old(self):
        self.server.no_hook('post-receive')
        self.assertEqual(1, self.start('publish', content=changed()))
        self.assertEqual(([DATA_COMMIT], 162, []), (self.server.log(), self.server.number(), self.events()))
        self.assertIn('the public address did not give the new database', self.page.read_text())

    def test_the_next_run_ends_the_work(self):
        self.stop_after_the_data(changed())
        self.assertEqual(0, self.next_run(changed()))
        self.assertEqual([DATA_COMMIT, ('[11.01.2027] Update Vehicle and Stations', 'github-actions[bot]', [CONFIG])], self.server.log())
        self.assertEqual((163, sha(changed()), [('published', 163)]), (self.server.number(), self.data(), self.events()))

    def test_the_next_run_has_newer_data(self):
        self.stop_after_the_data(changed())
        newer = changed('NEWER NAME')
        self.assertEqual(0, self.next_run(newer))
        self.assertEqual((3, 163, sha(newer)), (len(self.server.log()), self.server.number(), self.data()))

    def test_the_next_run_has_the_old_data_again(self):
        """Phones with an older number can have the unfinished database as 162, so the good one gets a new number."""
        self.stop_after_the_data(changed())
        self.assertEqual(0, self.next_run(published(NEW)))
        self.assertEqual((163, sha(published(NEW))), (self.server.number(), self.data()))

    def test_the_next_run_compares_with_the_released_version(self):
        """8 lines go in the unfinished database, 4 more on the next day. That is 12 against the version the phones have."""
        self.stop_after_the_data(changed('X', *without_lines(8)))
        self.assertEqual(1, self.next_run(changed('X', *without_lines(12))))
        self.assertEqual((1, 162, [('lines-missing', 162)]), (len(self.server.log()), self.server.number(), self.events()))
        self.assertIn('lines removed: 12, the limit is 10', self.page.read_text())

    def test_the_next_run_has_bad_data(self):
        self.stop_after_the_data(changed())
        self.assertEqual(1, self.next_run(database(published(NEW), 'DELETE FROM SOF_VEST').read_bytes()))
        self.assertEqual((1, 162), (len(self.server.log()), self.server.number()))

    def test_somebody_pushes_between_the_two(self):
        self.before_the_number(self.server.somebody_pushes)
        self.assertEqual(1, self.start('publish', content=changed()))
        self.assertEqual((['Something else'], 162, []), ([commit[0] for commit in self.server.log()[1:]], self.server.number(), self.events()))
        self.assertEqual(0, self.next_run(changed()))
        self.assertEqual((3, 163), (len(self.server.log()), self.server.number()))


class TwoRuns(Publishing):

    def test_the_second_one_starts_from_the_same_commit(self):
        second = self.server.checkout()
        self.assertEqual(0, self.start('publish', content=changed()))
        self.assertEqual(1, self.start('publish', content=changed('OTHER'), checkout=second))
        self.assertEqual(([DATA_COMMIT, NUMBER_COMMIT], 163, sha(changed())), (self.server.log(), self.server.number(), self.data()))

    def test_the_second_one_starts_in_the_middle_with_the_same_data(self):
        codes = []
        self.before_the_number(lambda: codes.append(self.start('publish', content=changed())))
        codes.append(self.start('publish', content=changed()))
        self.assertEqual([0, 1], codes)
        self.assertEqual(([DATA_COMMIT, NUMBER_COMMIT], 163, [('published', 163)]), (self.server.log(), self.server.number(), self.events()))

    def test_the_second_one_starts_in_the_middle_with_other_data(self):
        codes = []
        self.before_the_number(lambda: codes.append(self.start('publish', content=changed('OTHER'))))
        codes.append(self.start('publish', content=changed()))
        self.assertEqual([0, 1], codes)
        self.assertEqual([DATA_COMMIT[0], DATA_COMMIT[0], NUMBER_COMMIT[0]], [commit[0] for commit in self.server.log()])
        self.assertEqual((163, sha(changed('OTHER')), [('published', 163)]), (self.server.number(), self.data(), self.events()))

    def test_the_second_one_starts_after_the_first(self):
        self.assertEqual(0, self.start('publish', content=changed()))
        self.assertEqual(0, self.start('publish', content=changed(), event='schedule', action=''))
        self.assertEqual(0, self.start('publish', content=changed()))
        self.assertEqual((2, 163, [('published', 163), ('no-change', 163)]), (len(self.server.log()), self.server.number(), self.events()))


class MissingLines(Publishing):

    def setUp(self):
        super().setUp()
        self.twelve = changed('X', *without_lines(12))
        self.assertEqual(1, self.start('publish', FRIDAY, self.twelve))
        self.assertEqual(([], [('lines-missing', 162)]), (self.server.log(), self.events()))

    def test_the_comment(self):
        body = self.github.comments[0]['body']
        missing = issue.events(self.github, 7)[0].lines
        self.assertEqual(12, len(missing))
        for line in missing:
            self.assertRegex(body.split('\n', 1)[1], r'%s\b' % line)
        self.assertIn('The second try is on 12.01.2027 or later', body)

    def test_the_same_lines_go_out_after_two_working_days(self):
        self.assertEqual(1, self.start('publish', MONDAY, self.twelve))
        self.assertEqual((162, 1), (self.server.number(), len(self.github.comments)))
        self.assertEqual(0, self.start('publish', TUESDAY, self.twelve, event='schedule', action=''))
        self.assertEqual((163, sha(self.twelve), [('lines-missing', 162), ('published', 163)]), (self.server.number(), self.data(), self.events()))

    def test_the_lines_are_back(self):
        self.assertEqual(0, self.start('publish', TUESDAY, changed()))
        self.assertEqual((163, sha(changed())), (self.server.number(), self.data()))

    def test_other_lines_start_again(self):
        thirteen = changed('X', *without_lines(13))
        self.assertEqual(1, self.start('publish', TUESDAY, thirteen))
        self.assertEqual((162, 2), (self.server.number(), len(self.github.comments)))
        self.assertEqual(1, self.start('publish', '2027-01-13', thirteen))
        self.assertEqual(0, self.start('publish', '2027-01-14', thirteen))
        self.assertEqual(163, self.server.number())

    def test_a_second_fault_is_final(self):
        self.assertEqual(1, self.start('publish', TUESDAY, changed('X', *without_lines(12), "UPDATE SOF_STAT SET STAT_LATITUDE = '' WHERE PK_STAT_ID = 5")))
        self.assertEqual((162, 1), (self.server.number(), len(self.github.comments)))

    def test_a_stranger_cannot_give_the_yes(self):
        body = self.github.comments.pop()['body']
        self.github.write(body, 'somebody', 'User')
        self.assertEqual(1, self.start('publish', TUESDAY, self.twelve))
        self.assertEqual((162, [('lines-missing', 162)]), (self.server.number(), self.events()))


class Restore(Publishing):

    def test_an_earlier_version_gets_a_higher_number(self):
        self.assertEqual(0, self.start('restore', '2027-01-09', version=161))     # a Saturday: the calendar is only for new data
        date = '[09.01.2027] Update Vehicle and Stations'
        self.assertEqual([(date + ' (data)', 'github-actions[bot]', sorted(releases.DATA_FILES)), (date, 'github-actions[bot]', [CONFIG])], self.server.log())
        self.assertEqual(163, self.server.number())
        for path in releases.DATA_FILES:
            self.assertEqual(sha(published(161, path)), sha(self.server.file(path)))
        self.assertEqual([('restored', 163)], self.events())
        self.assertIn('| lines added | 1: BUS 40 |', self.page.read_text())

    def test_and_back_again(self):
        self.assertEqual(0, self.start('restore', version=161))
        self.assertEqual(0, self.start('restore', version=162))
        self.assertEqual((164, sha(published(162))), (self.server.number(), self.data()))
        self.assertEqual(1, self.start('restore', version=162))
        self.assertIn('has the same data as the current one', self.page.read_text())
        self.assertEqual(164, self.server.number())

    def test_refused(self):
        for version, text in ((162, 'version 162 is the current one'), (134, 'version 134 was never published'), (170, 'version 170 was never published'), ('', 'restore needs the number of a version')):
            self.assertEqual(1, self.start('restore', version=version))
            self.assertIn(text, self.page.read_text())
        self.assertEqual(([], 162, []), (self.server.log(), self.server.number(), self.events()))

    def test_a_broken_one_is_refused(self):
        seed = self.server.checkout()
        for number, content in ((163, database(published(NEW), 'DELETE FROM SOF_VEST').read_bytes()), (164, published(NEW))):
            (seed / DATABASE).write_bytes(content)
            (seed / CONFIG).write_bytes(releases.NUMBER.sub(b'\\g<1>%d\\g<3>' % number, (seed / CONFIG).read_bytes()))
            run(seed, 'git', 'commit', '-qam', 'by hand')
        run(seed, 'git', 'push', '-q')
        self.assertEqual(1, self.start('restore', version=163))
        self.assertIn('too few line stops: 0', self.page.read_text())
        self.assertEqual(164, self.server.number())

    def test_the_number_comes_last_here_too(self):
        self.server.no_hook('post-receive')
        self.assertEqual(1, self.start('restore', version=161))
        self.assertEqual((1, 162), (len(self.server.log()), self.server.number()))


class Clock:
    """A clock that only moves when somebody sleeps or downloads."""

    def __init__(self, answers):
        self.now, self.answers, self.asked = 0, answers, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def answer(self, address):
        self.asked.append(self.now)
        value = self.answers(self.now)
        self.now += 3
        return value


class WaitForThePublicAddress(unittest.TestCase):

    def wait(self, answers):
        clock = Clock(answers)
        with mock.patch('publish.public_sha', clock.answer):
            publish.wait_for_public(publish.Target(), 'new', clock)
        return clock

    def test_more_than_five_minutes_between_two_good_answers(self):
        self.assertGreater(publish.Target().gap, 300)
        clock = self.wait(lambda now: 'new')
        self.assertGreater(clock.asked[-1] - clock.asked[0], 300)

    def test_an_old_copy_starts_the_time_again(self):
        clock = self.wait(lambda now: 'old' if now < 100 or 300 < now < 330 else 'new')
        self.assertGreater(clock.asked[-1], 330 + 300)

    def test_it_gives_up(self):
        for answers in (lambda now: 'old', lambda now: None, lambda now: 'new' if now % 2 else 'old'):
            self.assertRaisesRegex(Problem, 'did not give the new database', self.wait, answers)

    def test_the_real_settings(self):
        target = publish.Target()
        self.assertEqual('https://raw.githubusercontent.com/zdravko-nestorov/Sofbus-24/master/HoloDesign-ver.3/ConfigData/Databases/sofbus24.db', target.public)
        self.assertEqual(('origin', 'master'), (target.remote, target.branch))
        self.assertGreater(target.limit, 2 * target.gap)
        self.assertNotIn('--force', inspect.getsource(publish))

    def test_the_sha_of_a_file(self):
        path = database(b'some bytes')
        self.assertEqual(hashlib.sha256(b'some bytes').hexdigest(), publish.public_sha(path.as_uri()))
        with mock.patch('builtins.print'):
            self.assertIsNone(publish.public_sha(path.with_name('missing').as_uri()))


class History(unittest.TestCase):

    def test_the_real_one(self):
        for number in (160, 161, 162):
            self.assertTrue(releases.find(real_repo(), number).startswith(COMMITS[number]))
        self.assertIsNone(releases.find(real_repo(), 134))      # this number was skipped
        self.assertGreaterEqual(releases.released(real_repo()).number, 162)

    def test_a_short_history_is_refused(self):
        server = Server()
        folder = server.folder / 'short'
        run(server.folder, 'git', 'clone', '-q', '--depth', '1', server.git_folder.as_uri(), str(folder))
        self.assertRaisesRegex(Problem, 'no full history', releases.released, folder)


if __name__ == '__main__':
    unittest.main()
