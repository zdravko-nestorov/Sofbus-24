"""Reads the workflow as text, because Python has no reader for this format."""

import re
import unittest

from kit_for_tests import HERE


def workflow():
    for path in (HERE.parent / 'update-stations.yml', HERE.parent.parent / 'workflows' / 'update-stations.yml'):
        if path.exists():
            return path.read_text(encoding='utf-8')
    raise SystemExit('update-stations.yml not found')


class Workflow(unittest.TestCase):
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

    def starts(self, event, action):
        """The jobs that a start gives, when no job fails. Answers a condition like GitHub does: == does not look at upper and lower case."""
        found = set()
        for name, lines in self.jobs().items():
            condition = next(line.strip()[4:] for line in lines if line.startswith('    if: '))
            if name == 'tell':
                continue
            self.assertRegex(condition, r"^(github\.event_name == 'schedule' \|\| )?inputs\.action == '\w+'( \|\| inputs\.action == '\w+')*$")
            if event == 'schedule' and 'github.event_name' in condition or (action or '').lower() in re.findall("inputs.action == '(\\w+)'", condition):
                found.add(name)
        return found

    def test_what_each_start_does(self):
        self.assertEqual({'generate', 'publish'}, self.starts('schedule', None))
        self.assertEqual({'generate'}, self.starts('workflow_dispatch', 'test'))
        self.assertEqual({'generate', 'publish'}, self.starts('workflow_dispatch', 'publish'))
        self.assertEqual({'restore'}, self.starts('workflow_dispatch', 'restore'))
        for action in ('', None, 'none', 'publish ', 'true', 'schedule'):
            self.assertEqual(set(), self.starts('workflow_dispatch', action))

    def test_who_may_push(self):
        self.assertEqual({'publish', 'restore'}, {name for name, lines in self.jobs().items() if any('contents: write' in line for line in lines)})
        self.assertEqual({'publish', 'restore'}, {name for name in self.jobs() for step in self.steps(name) if 'publish.py' in step})
        self.assertIn('\npermissions: {}\n', self.text)
        # GitHub skips a job when the one before failed. always() and cancelled() would change that.
        self.assertIn('    needs: generate', self.jobs()['publish'])
        self.assertEqual({'generate', 'tell'}, {name for name, lines in self.jobs().items() if re.search(r'always\(|cancelled\(|failure\(', '\n'.join(lines))})

    def test_a_failure_is_told(self):
        lines = '\n'.join(self.jobs()['tell'])
        self.assertIn("if: always() && inputs.action != 'test' && (contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled'))", lines)
        self.assertIn('needs: [generate, publish, restore]', lines)
        for name in ('generate', 'publish', 'restore'):
            self.assertIn('needs.%s.outputs.failure' % name, lines)
            self.assertIn('      failure: ${{ steps.work.outputs.failure }}', self.jobs()[name])
            self.assertIn('.github/scripts/stations/', next(step for step in self.steps(name) if 'id: work' in step))
        self.assertEqual({'tell'}, {name for name, lines in self.jobs().items() if any('issues: write' in line for line in lines)})

    def test_no_input_in_a_command(self):
        self.assertEqual(['  ACTION: ${{ inputs.action }}', '  VERSION: ${{ inputs.version }}', '  LINES_STOPPED: ${{ inputs.lines_stopped }}'], [line for line in self.lines if '{{ inputs.' in line])
        for line in self.lines:
            if re.match(r'\s*(- )?run:', line):
                self.assertNotIn('${{', line)
                self.assertNotRegex(line, r'run: *[|>]')

    def test_how_it_starts(self):
        self.assertEqual(['  workflow_dispatch:', '  schedule:'], [line for line in self.blocks(self.lines, 0)['on'] if re.match('  \\w', line)])
        self.assertIn('        default: test', self.lines)
        self.assertIn('        default: false', self.lines)

    def test_the_schedule(self):
        """One time, on Tuesday, and not at a minute when GitHub is busy."""
        [cron] = [line for line in self.lines if '- cron' in line]
        self.assertRegex(cron, r"^    - cron: '([1-9]|[1-5]\d) \d+ \* \* 2'$")
        self.assertNotRegex(cron, r"'30 ")


if __name__ == '__main__':
    unittest.main()
