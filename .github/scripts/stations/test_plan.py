import os
import pathlib
import re
import unittest
from unittest import mock

import gate
import issue
import plan
import releases
from kit_for_tests import HERE, FakeGitHub, Server, day

LINES = frozenset('BUS %d' % number for number in range(1, 13))
UNKNOWN = ('', None, 'Publish ', ' publish', 'Publish', 'PUBLISH', 'publish\n', 'schedule', 'none', 'true', 'test,publish', 0, True)


def state(done='2026-12-19', unfinished=False, refused=None, number=162):
    pending = issue.Event(issue.LINES_MISSING, day(refused), number, LINES) if refused else None
    return plan.State(releases.Release(number, 'abc', day('2026-12-19')), day(done), unfinished, pending)


def no_state():
    raise AssertionError('the state is not needed here')


class Decide(unittest.TestCase):

    def plan(self, event, action, today, now=None, version=''):
        return plan.decide(event, action, day(today), (lambda: now) if now else no_state, version)

    def expect(self, mode, reason, failed, got):
        self.assertEqual((mode, failed), (got.mode, got.failed), got.reason)
        self.assertIn(reason, got.reason)

    def test_the_schedule_in_the_holidays_asks_nobody(self):
        self.expect('none', 'not allowed, holidays', False, self.plan('schedule', '', '2026-12-29'))
        self.expect('none', 'not allowed, holidays', False, self.plan('schedule', '', '2027-01-07'))
        self.expect('none', 'not allowed, holidays', False, self.plan('schedule', '', '2027-05-04'))
        self.expect('none', 'not allowed, weekend', False, self.plan('schedule', '', '2027-01-09'))

    def test_the_schedule_publishes_when_it_is_due(self):
        self.expect('publish', 'due since 05.01.2027', False, self.plan('schedule', '', '2027-01-08', state()))
        self.expect('none', 'nothing due until 12.01.2027', False, self.plan('schedule', '', '2027-01-11', state('2027-01-08')))
        self.expect('publish', 'due since 12.01.2027', False, self.plan('schedule', '', '2027-01-12', state('2027-01-08')))
        self.expect('none', 'nothing due until 19.01.2027', False, self.plan('schedule', '', '2027-01-12', state('2027-01-12')))     # the second start of the day
        self.expect('publish', 'not finished', False, self.plan('schedule', '', '2027-01-11', state('2027-01-08', unfinished=True)))

    def test_the_schedule_waits_two_working_days_for_the_second_try(self):
        for today in ('2027-01-19', '2027-01-20'):
            self.expect('none', 'the second try is on 21.01.2027 or later', False, self.plan('schedule', '', today, state(refused='2027-01-19')))
        self.expect('publish', 'second try', False, self.plan('schedule', '', '2027-01-21', state(refused='2027-01-19')))

    def test_by_hand(self):
        for today in ('2026-12-29', '2027-01-09', '2027-01-11'):
            self.expect('test', 'publishes nothing', False, self.plan('workflow_dispatch', 'test', today))
        self.expect('publish', 'by hand', False, self.plan('workflow_dispatch', 'publish', '2027-01-11', state('2027-01-08')))

    def test_a_start_by_hand_obeys_the_calendar(self):
        self.expect('none', 'not allowed, holidays', True, self.plan('workflow_dispatch', 'publish', '2026-12-29'))
        self.expect('none', 'not allowed, holidays', True, self.plan('workflow_dispatch', 'publish', '2027-03-03'))
        self.expect('none', 'not allowed, weekend', True, self.plan('workflow_dispatch', 'publish', '2027-01-09'))

    def test_restore(self):
        self.expect('restore', 'version 160', False, self.plan('workflow_dispatch', 'restore', '2026-12-29', state(), '160'))
        for version in ('', None, ' 160', '160\n', '-1', '1.5', '160; ls', '$(ls)', '١٦٠', 'latest'):
            self.expect('none', 'needs the number of a version', True, self.plan('workflow_dispatch', 'restore', '2026-12-29', None, version))

    def test_an_empty_or_unknown_choice_publishes_nothing(self):
        for action in UNKNOWN:
            self.expect('none', 'unknown choice', True, self.plan('workflow_dispatch', action, '2027-01-19', state()))
        for event in ('push', 'pull_request', 'Schedule', 'repository_dispatch', '', None):
            for action in ('publish', 'restore', ''):
                self.expect('none', 'unknown choice', True, self.plan(event, action, '2027-01-19', state(), '160'))
        # The schedule has no choice. What stands there changes nothing.
        self.expect('none', 'nothing due', False, self.plan('schedule', 'publish', '2027-01-11', state('2027-01-08')))


class Judge(unittest.TestCase):

    def judge(self, verdict, now, today='2027-01-21', lines=LINES):
        return plan.judge(gate.Result(verdict, [], missing_lines=sorted(lines)), now, day(today))[0]

    def test_without_missing_lines(self):
        self.assertEqual(plan.GO, self.judge(gate.GOOD, state()))
        self.assertEqual(plan.GO, self.judge(gate.GOOD, state(refused='2027-01-19'), lines=()))                      # all back
        self.assertEqual(plan.GO, self.judge(gate.GOOD, state(refused='2027-01-19'), today='2027-01-20', lines=()))  # all back early
        self.assertEqual(plan.NOTHING_NEW, self.judge(gate.NO_CHANGE, state()))
        self.assertEqual(plan.GO, self.judge(gate.NO_CHANGE, state(unfinished=True)))

    def test_the_second_try(self):
        self.assertEqual(plan.FIRST_REFUSAL, self.judge(gate.ONLY_LINES, state()))
        self.assertEqual(plan.WAIT, self.judge(gate.ONLY_LINES, state(refused='2027-01-19'), today='2027-01-20'))
        self.assertEqual(plan.GO, self.judge(gate.ONLY_LINES, state(refused='2027-01-19')))

    def test_other_lines_are_a_new_first_refusal(self):
        one_more, one_less = LINES | {'TRAM 1'}, LINES - {'BUS 1'}
        for lines in (one_more, one_less):
            self.assertEqual(plan.FIRST_REFUSAL, self.judge(gate.ONLY_LINES, state(refused='2027-01-19'), lines=lines))

    def test_every_other_refusal_is_final(self):
        self.assertEqual(plan.REFUSED, self.judge(gate.REFUSED, state()))
        self.assertEqual(plan.REFUSED, self.judge(gate.REFUSED, state(refused='2027-01-19')))


class ReadState(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.repo = Server().checkout()

    def read(self, *events):
        return plan.read_state(self.repo, [issue.Event(kind, day(date), number, LINES) for kind, date, number in events])

    def test_from_the_history(self):
        now = self.read()
        self.assertEqual((162, day('2026-12-19'), False, None), (now.release.number, now.last_done, now.unfinished, now.pending))

    def test_a_check_without_a_change_counts(self):
        self.assertEqual(day('2027-01-08'), self.read((issue.NOTHING_NEW, '2027-01-08', 162)).last_done)
        self.assertEqual(day('2026-12-19'), self.read((issue.LINES_MISSING, '2027-01-08', 162)).last_done)

    def test_which_refusal_still_counts(self):
        self.assertEqual(day('2027-01-08'), self.read((issue.LINES_MISSING, '2027-01-08', 162)).pending.day)
        self.assertEqual(day('2027-01-12'), self.read((issue.LINES_MISSING, '2027-01-08', 162), (issue.LINES_MISSING, '2027-01-12', 162)).pending.day)
        self.assertIsNone(self.read((issue.LINES_MISSING, '2027-01-08', 162), (issue.NOTHING_NEW, '2027-01-12', 162)).pending)
        self.assertIsNone(self.read((issue.LINES_MISSING, '2026-12-08', 161)).pending)


class TheScript(unittest.TestCase):

    def run_it(self, api, today='2027-01-08', **env):
        output, page = (Server().folder / name for name in ('output', 'page'))
        settings = dict(GITHUB_TOKEN='x', GITHUB_REPOSITORY='owner/repo', GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY=str(page), EVENT='', ACTION='', VERSION='')
        with mock.patch.dict(os.environ, {**settings, **env}), mock.patch('issue.github', lambda *_: api), \
                mock.patch('calendar_rules.today', lambda: day(today)), mock.patch('builtins.print'), \
                mock.patch('plan.read_state', lambda repo, events: state()):
            code = plan.main()
        return code, output.read_text(), page.read_text() if page.exists() else ''

    def test_output_and_page(self):
        code, output, page = self.run_it(FakeGitHub(), EVENT='schedule')
        self.assertEqual((0, 'mode=publish\n'), (code, output))
        self.assertIn('| Reason | due since 05.01.2027 |', page)
        self.assertRegex(page, r'\| Look at the calendar and the last update \| done \| \d+\.\d s \|')
        code, output, page = self.run_it(None, today='2026-12-29', EVENT='schedule')
        self.assertEqual((0, 'mode=none\n'), (code, output))
        self.assertIn('not allowed, holidays', page)
        code, output, page = self.run_it(None, EVENT='workflow_dispatch', ACTION='test')
        self.assertEqual((0, 'mode=test\n', ''), (code, output, page), 'the page of a test starts with its answer')

    def test_an_empty_choice(self):
        self.assertEqual((1, 'mode=none\n'), self.run_it(None, EVENT='workflow_dispatch')[:2])

    def test_without_the_issue(self):
        code, output, page = self.run_it(FakeGitHub(author='somebody'), EVENT='schedule')
        self.assertEqual((1, 'mode=none\n'), (code, output))
        self.assertIn('there is no open issue', page)


def workflow():
    for path in (HERE.parent / 'update-stations.yml', HERE.parent.parent / 'workflows' / 'update-stations.yml'):
        if path.exists():
            return path.read_text(encoding='utf-8')
    raise SystemExit('update-stations.yml not found')


class Workflow(unittest.TestCase):
    """Reads the workflow as text, because Python has no reader for this format."""

    text = workflow()
    lines = [line for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]

    def blocks(self, lines, indent):
        """name -> its lines, for everything that starts at this indent."""
        found = {}
        for line in lines:
            if re.match(' {%d}[\\w-]' % indent, line):
                name = line.strip().split(':')[0]
                found[name] = [line]
            elif found and line.startswith(' ' * indent):
                found[name].append(line)
        return found

    def jobs(self):
        return self.blocks(self.blocks(self.lines, 0)['jobs'][1:], 2)

    def steps(self, job):
        steps = []
        for line in self.jobs()[job]:
            if line.startswith('      - '):
                steps.append([])
            if steps:
                steps[-1].append(line)
        return ['\n'.join(step) for step in steps]

    def condition(self, lines, indent):
        return next((line.strip()[4:] for line in lines if re.match(' {%d}if: ' % indent, line)), None)

    def allows(self, condition, mode):
        """Answers a condition like GitHub does: == does not look at upper and lower case, and a missing output is an empty text."""
        self.assertRegex(condition, r"^needs\.plan\.outputs\.mode == '\w+'( \|\| needs\.plan\.outputs\.mode == '\w+')*$")
        return any(value.lower() == (mode or '').lower() for value in re.findall("'(\\w+)'", condition))

    def test_who_may_push(self):
        writers = {name for name, lines in self.jobs().items() if any('contents: write' in line for line in lines)}
        self.assertEqual({'publish', 'restore'}, writers)
        pushing = {name for name in self.jobs() for step in self.steps(name) if 'publish.py' in step}
        self.assertEqual({'publish', 'restore'}, pushing)
        self.assertIn('\npermissions: {}\n', self.text)

    def test_nothing_is_pushed_without_a_clear_yes(self):
        for job in ('publish', 'restore'):
            lines = self.jobs()[job]
            step = next(step for step in self.steps(job) if 'publish.py' in step).splitlines()
            for condition in (self.condition(lines, 4), self.condition(step, 8)):
                self.assertTrue(self.allows(condition, job))
                for mode in ('', None, 'none', 'test', 'publish ', 'true', {'publish': 'restore', 'restore': 'publish'}[job]):
                    self.assertFalse(self.allows(condition, mode), (job, mode))
            self.assertIn('publish.py ' + job, '\n'.join(step))
        # If a job before fails or is skipped, GitHub skips the next one. always() and cancelled() would change that.
        self.assertEqual(['generate'], [name for name, lines in self.jobs().items() if re.search(r'always\(|cancelled\(|failure\(', '\n'.join(lines))])
        self.assertIn('    needs: [plan, generate]', self.jobs()['publish'])

    def test_the_mode_comes_only_from_the_script(self):
        self.assertIn('      mode: ${{ steps.plan.outputs.mode }}', self.jobs()['plan'])
        step = next(step for step in self.steps('plan') if 'id: plan' in step)
        self.assertIn('run: python3 .github/scripts/stations/plan.py', step)

    def test_no_input_in_a_command(self):
        self.assertEqual(['  ACTION: ${{ inputs.action }}', '  VERSION: ${{ inputs.version }}'], [line for line in self.lines if 'inputs.' in line])
        self.assertIn('  ACTION: ${{ inputs.action }}', self.blocks(self.lines, 0)['env'])
        for line in self.lines:
            if re.match(r'\s*(- )?run:', line):
                self.assertNotIn('${{', line)
                self.assertNotRegex(line, r'run: *[|>]')

    def test_how_it_starts(self):
        self.assertEqual(['  workflow_dispatch:', '  schedule:'], [line for line in self.blocks(self.lines, 0)['on'] if re.match('  \\w', line)])
        self.assertIn('        default: test', self.lines)

    def test_the_schedule(self):
        """Two times, because GitHub can drop one. Only on working days, in the day in Sofia."""
        times = [re.fullmatch(r"    - cron: '(\d+) (\d+) \* \* 1-5'", line) for line in self.lines if '- cron' in line]
        self.assertEqual(2, len(times))
        for time in times:
            self.assertIn(int(time[2]) + 2, range(8, 17), 'the hour in Sofia in winter, one more in summer')
            self.assertNotIn(int(time[1]), (0, 30), 'at these minutes GitHub is busy')


if __name__ == '__main__':
    unittest.main()
