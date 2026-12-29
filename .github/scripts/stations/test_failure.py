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
TITLES = ['## 🚏 Спирките не са обновени', '### 🔎 Защо', '### %s Нормално ли е', '### 👉 Какво да направиш']
BY_HAND = '1. Отвори [страницата на обновяването](https://github.com/zdravko-nestorov/Sofbus-24/actions/workflows/update-stations.yml)\n2. Натисни **Run workflow**\n3. Избери `publish`\n'


class Text(unittest.TestCase):

    def text(self, left, sign, today='2027-01-12'):
        """The parts of the text: why, is it normal, what to do."""
        text = failure.text(left, releases.Release(163, 'abc', day('2026-12-23')), day(today), RUN)
        titles = [title.replace('%s', sign) for title in TITLES]
        self.assertEqual(titles, [line for line in text.splitlines() if line.startswith('#')])
        first, why, normal, do = re.split(r'^#+ .*\n\n', text, flags=re.M)[1:]
        self.assertEqual('Приложението продължава с версия **163** от 23.12.2026.\n\n', first)
        do, end = do.split('\n\n---\n\n')      # without the empty line Markdown makes a title of the line before
        self.assertEqual('[Виж пускането](%s) · @zdravko-nestorov' % RUN, end)
        self.assertNotIn('%(', text)
        return self.without_space(why.removesuffix('\n\n')), self.without_space(normal.removesuffix('\n\n')), self.without_space(do)

    def without_space(self, part):
        """A part that ends with a list has an empty line for Gmail after it, and no other part has one."""
        inside, space, after = part.partition('\n\n<br>')
        self.assertEqual(('', bool(re.match(r'- |\d\. ', inside.splitlines()[-1]))), (after, bool(space)))
        return inside

    def told(self, *args):
        """What a script leaves, as the last job gets it."""
        with mock.patch('summary.output') as output:
            (failure.tell_result if isinstance(args[0], gate.Result) else failure.tell)(*args)
        name, left = output.call_args[0]
        self.assertEqual(('failure', 1), (name, len(left.splitlines())))
        return left

    def test_missing_lines(self):
        left = self.told(gate.Result(gate.ONLY_LINES, ['x'], missing_lines=['BUS 294', 'BUS 58', 'BUS Х10', 'BUS У2', 'BUS 9А', 'BUS Х9', 'BUS У1', 'BUS 802', 'METRO1 М1', 'TRAM 92', 'TRAM 21', 'TROLLEY 5']))
        missing = 'Липсват **12 линии**, а границата е 10:\n- **Автобуси:** 58, 294, 802, 9А, У1, У2, Х9, Х10\n- **METRO1:** М1\n- **Трамваи:** 21, 92\n- **Тролеи:** 5'
        for today, next_one in (('2027-01-05', '12.01.2027'), ('2026-12-22', '29.12.2026'), ('2027-07-07', '13.07.2027')):
            self.assertEqual((missing, '**Да, вероятно.** По празници и през ваканциите сайтът крие линиите, които не се движат.', '**Нищо.** Следващият опит е във вторник, %s.' % next_one), self.text(left, '✅', today))
        for today in ('2027-01-12', '2027-06-14', '2027-10-05'):
            self.assertEqual((missing, '**Не е сигурно.** Сега няма празници или ваканция, а толкова линии рядко спират наведнъж.',
                              'Виж дали линиите наистина са спрени. Ако са:\n\n' + BY_HAND + '4. Сложи отметка на **The missing lines really stopped**\n5. Натисни зеления бутон **Run workflow**'), self.text(left, '❔', today))

    def test_the_site(self):
        self.assertEqual(('Сайтът на градския транспорт не отговори или не даде използваеми данни:\n- `the database is empty`', '**Да, случва се.**',
                          '**Нищо.** Следващият опит е във вторник, 19.01.2027.\n\nАко не искаш да чакаш, утре:\n\n' + BY_HAND + '4. Натисни зеления бутон **Run workflow**'),
                         self.text(self.told(gate.Result(gate.REFUSED, ['the database is empty'], broken=True)), '✅'))

    ASK = '1. Отвори Claude за Софбус 24\n2. Дай му [това пускане](%s)' % RUN

    def test_another_refusal(self):
        self.assertEqual(('Проверката отказа новите данни:\n- `stops removed: 95, the limit is 80`\n- `too few lines: 3`', '**Не.**', self.ASK),
                         self.text(self.told(gate.Result(gate.REFUSED, ['stops removed: 95, the limit is 80', 'too few lines: 3'])), '⚠️'))

    def test_it_stopped(self):
        self.assertEqual(('Обновяването спря, преди да свърши:\n- `the push was refused`\n\nТелефоните имат добра база, защото номерът на новата излиза последен.', '**Не.**', self.ASK),
                         self.text(self.told(failure.STOPPED, ['the push was refused']), '⚠️'))

    def test_an_unknown_failure_has_a_text_too(self):
        for left in ('', None, 'no json', '[]', '{}', '{"kind": "other"}', '{"kind": "lines"}', '{"kind": []}'):
            self.assertEqual(('Проверката отказа новите данни:\n- `the run left no reason`', '**Не.**', self.ASK), self.text(left, '⚠️'))

    def test_a_reason_cannot_leave_its_place(self):
        why, _, _ = self.text(json.dumps({'kind': 'refused', 'reasons': ['a ` @someone\n\n# b' + 'x' * 5000] * 50, 'lines': []}), '⚠️')
        self.assertEqual(6, len(why.splitlines()))
        self.assertIn('- `a @someone # bxxx', why)
        self.assertLess(len(why), 1200)


if __name__ == '__main__':
    unittest.main()
