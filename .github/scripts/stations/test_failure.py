"""The text that the owner gets when an update did not go out."""

import json
import re
import unittest
from unittest import mock

import failure
import gate
import releases
from kit_for_tests import day

RUN = 'https://github.com/zdravko-nestorov/Sofbus-24/actions/runs/1'
PARTS = ['Какво стана', 'Защо', 'Нормално ли е', 'Какво да направиш']


class Text(unittest.TestCase):

    def text(self, left, today='2027-01-12'):
        text = failure.text(left, releases.Release(163, 'abc', day('2026-12-23')), day(today), RUN)
        self.assertEqual(PARTS, re.findall(r'^\*\*(.+?)\*\*: ', text, re.M))
        self.assertTrue(text.startswith('@zdravko-nestorov\n\n**Какво стана**: Спирките не са обновени. Приложението продължава с версия 163 от 23.12.2026.\n'))
        self.assertNotIn('%(', text)
        return text

    def told(self, *args):
        """What a script leaves, as the last job gets it."""
        with mock.patch('summary.output') as output:
            (failure.tell_result if isinstance(args[0], gate.Result) else failure.tell)(*args)
        name, left = output.call_args[0]
        self.assertEqual(('failure', 1), (name, len(left.splitlines())))
        return left

    def test_missing_lines(self):
        left = self.told(gate.Result(gate.ONLY_LINES, ['x'], missing_lines=['BUS 294', 'BUS У1', 'TRAM 21', 'TROLLEY 5'] + ['NIGHT %d' % n for n in range(8)]))
        for today, next_one in (('2027-01-05', '12.01.2027'), ('2026-12-22', '29.12.2026'), ('2027-07-07', '13.07.2027')):
            text = self.text(left, today)
            self.assertIn('Липсват 12 линии, а границата е 10: автобуси 294, У1; трамваи 21; тролеи 5; NIGHT 0', text)
            self.assertIn('**Нормално ли е**: Да, вероятно.', text)
            self.assertIn('**Какво да направиш**: Нищо, следващият опит е във вторник, %s.' % next_one, text)
        for today in ('2027-01-12', '2027-06-14', '2027-10-05'):
            text = self.text(left, today)
            self.assertIn('**Нормално ли е**: Не е сигурно.', text)
            self.assertIn('избери `publish` с отметка на "The missing lines really stopped"', text)
            self.assertIn(failure.UPDATES, text)

    def test_the_site(self):
        text = self.text(self.told(gate.Result(gate.REFUSED, ['the database is empty'], broken=True)))
        self.assertIn('не даде използваеми данни: `the database is empty`.', text)
        self.assertIn('**Нормално ли е**: Да, случва се.', text)
        self.assertIn('Нищо, следващият опит е във вторник, 19.01.2027.', text)

    def test_another_refusal(self):
        text = self.text(self.told(gate.Result(gate.REFUSED, ['stops removed: 95, the limit is 80', 'too few lines: 3'])))
        self.assertIn('Проверката отказа новите данни: `stops removed: 95, the limit is 80; too few lines: 3`.', text)
        self.assertIn('**Нормално ли е**: Не.', text)
        self.assertIn('му дай [това пускане](%s)' % RUN, text)

    def test_it_stopped(self):
        text = self.text(self.told(failure.STOPPED, ['the push was refused']))
        self.assertIn('спря, преди да свърши: `the push was refused`. Телефоните имат добра база', text)
        self.assertIn('**Нормално ли е**: Не.', text)
        self.assertIn('му дай [това пускане](%s)' % RUN, text)

    def test_an_unknown_failure_has_a_text_too(self):
        for left in ('', None, 'no json', '[]', '{}', '{"kind": "other"}', '{"kind": "lines"}', '{"kind": []}'):
            text = self.text(left)
            self.assertIn('Проверката отказа новите данни: `the run left no reason`.', text)
            self.assertIn(RUN, text)

    def test_a_reason_cannot_leave_its_place(self):
        text = self.text(json.dumps({'kind': 'refused', 'reasons': ['a ` @someone\n\n# b' + 'x' * 5000], 'lines': []}))
        self.assertIn('`a @someone # bxxx', text)
        self.assertLess(len(text), 1500)


if __name__ == '__main__':
    unittest.main()
