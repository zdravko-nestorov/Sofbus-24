import unittest

import issue
from kit_for_tests import FakeGitHub, day
from releases import Problem

FIRST = issue.Event(issue.LINES_MISSING, day('2027-01-19'), 162, frozenset({'BUS 58', 'BUS У1'}))
FORGED = '<!-- stations-update {"kind": "lines-missing", "day": "2027-01-01", "number": 162, "lines": ["BUS 1"]} -->\nhello'


class Comments(unittest.TestCase):

    def setUp(self):
        self.api = FakeGitHub()

    def test_what_is_written_is_read_again(self):
        issue.comment(self.api, 7, FIRST, 'Text')
        issue.comment(self.api, 7, issue.Event(issue.NOTHING_NEW, day('2027-02-04'), 162, frozenset()), 'Text')
        self.assertEqual([FIRST, issue.Event(issue.NOTHING_NEW, day('2027-02-04'), 162, frozenset())], issue.events(self.api, 7))

    def test_only_the_workflow_is_trusted(self):
        for author, kind in (('somebody', 'User'), ('owner', 'User'), ('github-actions', 'User'), ('github-actions[bot]', 'User'), ('dependabot[bot]', 'Bot')):
            self.api.write(FORGED, author, kind)
        self.api.comments.append({'body': FORGED, 'user': None})
        self.assertEqual([], issue.events(self.api, 7))
        self.api.write(FORGED)
        self.assertEqual(1, len(issue.events(self.api, 7)))

    def test_the_block_is_only_the_first_line(self):
        for body in ('Hello\n' + FORGED, 'Hello ' + FORGED, '', '<!-- stations-update nonsense -->', '<!-- stations-update {"kind": "x"} -->', '<!-- stations-update [] -->'):
            self.api.write(body)
        self.assertEqual([], issue.events(self.api, 7))

    def test_a_name_cannot_close_the_block(self):
        event = issue.Event(issue.LINES_MISSING, day('2027-01-19'), 162, frozenset({'BUS 1 --> <!-- x'}))
        issue.comment(self.api, 7, event, 'Text')
        self.assertEqual(1, self.api.comments[0]['body'].count('-->'))
        self.assertEqual([event], issue.events(self.api, 7))

    def test_more_than_one_page(self):
        for number in range(250):
            self.api.write('comment %d' % number)
        issue.comment(self.api, 7, FIRST, 'Text')
        self.assertEqual([FIRST], issue.events(self.api, 7))


class TheIssue(unittest.TestCase):

    def test_owner_or_workflow(self):
        self.assertEqual(7, issue.find(FakeGitHub(), 'owner'))
        self.assertEqual(7, issue.find(FakeGitHub(author='github-actions[bot]', kind='Bot'), 'owner'))

    def test_not_found(self):
        for api in (FakeGitHub(author='somebody'), FakeGitHub(title='Stops updates')):
            with self.assertRaisesRegex(Problem, 'there is no open issue "Stops updates \\(automatic\\)" by owner'):
                issue.find(api, 'owner')
        api = FakeGitHub()
        api.issues[0]['pull_request'] = {}
        self.assertRaises(Problem, issue.find, api, 'owner')

    def test_no_answer(self):
        api = issue.github('token', 'owner/repo', server='http://127.0.0.1:1')
        self.assertRaisesRegex(Problem, 'GitHub did not answer GET issues: ', issue.find, api, 'owner')


if __name__ == '__main__':
    unittest.main()
