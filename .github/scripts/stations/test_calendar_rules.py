import datetime
import unittest

import calendar_rules as rules
from kit_for_tests import day

# The days off of 2027 and 2028. No list of the government was found for these years, so the dates come from the text of the law, and two other calendars give the same dates.
# The law, Labour Code article 154: https://lex.bg/laws/ldoc/1594373121
# An accounting calendar, 249 and 248 working days: https://kik-info.com/spravochnik/calendar/2027/ and https://kik-info.com/spravochnik/calendar/2028/
# An open source library: https://github.com/vacanza/holidays, file snapshots/countries/BG_COMMON.json (it also has 1 November, which is only for schools)
DAYS_OFF = {
    2027: ('01-01, 03-03, 04-30, 05-01, 05-02, 05-03, 05-04, 05-06, 05-24, 09-06, 09-22, 12-24, 12-25, 12-26, 12-27, 12-28', 249),
    2028: ('01-01, 01-03, 03-03, 04-14, 04-15, 04-16, 04-17, 05-01, 05-06, 05-08, 05-24, 09-06, 09-22, 12-24, 12-25, 12-26, 12-27', 248),
}


class Holidays(unittest.TestCase):

    def test_all_days_off_of_two_years(self):
        for year, (expected, working_days) in DAYS_OFF.items():
            self.assertEqual(['%d-%s' % (year, text) for text in expected.split(', ')], sorted(map(str, rules.holidays(year))))
            days = [datetime.date(year, 1, 1) + datetime.timedelta(n) for n in range(366 if year == 2028 else 365)]
            self.assertEqual(working_days, sum(map(rules.is_working_day, days)))

    def test_easter(self):
        for text in ('2021-05-02', '2023-04-16', '2024-05-05', '2025-04-20', '2026-04-12', '2027-05-02', '2028-04-16'):
            self.assertEqual(day(text), rules.easter(int(text[:4])))


class AllowedDays(unittest.TestCase):

    def test_christmas_and_new_year(self):
        self.assertEqual('', rules.why_closed(day('2027-01-08')))       # a Friday, the first allowed day of 2027
        for text in ('2026-12-20', '2026-12-21', '2026-12-28', '2027-01-01', '2027-01-04', '2027-01-07', '2028-01-07'):
            self.assertEqual('not allowed, holidays (20 December to 7 January)', rules.why_closed(day(text)), text)
        self.assertEqual('', rules.why_closed(day('2028-12-19')))       # a Tuesday
        self.assertEqual('not allowed, holidays (20 December to 7 January)', rules.why_closed(day('2028-12-20')))

    def test_weekend_and_public_holidays(self):
        self.assertEqual('not allowed, weekend', rules.why_closed(day('2027-01-09')))
        self.assertEqual('not allowed, weekend', rules.why_closed(day('2027-01-10')))
        self.assertEqual('', rules.why_closed(day('2027-01-11')))
        for text in ('2027-03-03', '2027-04-30', '2027-05-03', '2027-05-04', '2028-05-08'):
            self.assertEqual('not allowed, holidays (public holiday)', rules.why_closed(day(text)), text)
        self.assertEqual('', rules.why_closed(day('2027-05-05')))
        self.assertEqual('', rules.why_closed(day('2027-11-01')))       # only the schools are closed


class Due(unittest.TestCase):

    def test_from_tuesday_every_week(self):
        done = day('2027-01-08')                                        # a Friday
        self.assertFalse(rules.is_due(day('2027-01-11'), done))
        self.assertTrue(rules.is_due(day('2027-01-12'), done))          # a Tuesday
        self.assertTrue(rules.is_due(day('2027-01-18'), done))
        done = day('2027-01-12')
        self.assertFalse(rules.is_due(day('2027-01-12'), done))
        self.assertFalse(rules.is_due(day('2027-01-18'), done))
        self.assertTrue(rules.is_due(day('2027-01-19'), done))

    def test_every_day_of_2027(self):
        """The workflow starts every working day and each update is published. Only two of them are not on a Tuesday."""
        published, done = [], day('2026-12-19')
        for number in range(365):
            now = day('2027-01-01') + datetime.timedelta(number)
            if not rules.why_closed(now) and rules.is_due(now, done):
                published.append(now)
                done = now
        tuesdays = [day('2027-01-12') + datetime.timedelta(7 * week) for week in range(49)]
        self.assertEqual(day('2027-12-14'), tuesdays[-1])               # the next one is in the Christmas holidays
        self.assertEqual(day('2027-05-04'), tuesdays[16])               # Easter, so the update is on Wednesday
        tuesdays[16] = day('2027-05-05')
        self.assertEqual([day('2027-01-08')] + tuesdays, published)     # a Friday, the first allowed day of the year

    def test_after_the_holidays(self):
        self.assertTrue(rules.is_due(day('2027-01-08'), day('2026-12-19')))

    def test_next_day(self):
        self.assertEqual(day('2027-01-12'), rules.next_due(day('2027-01-08')))
        self.assertEqual(day('2027-01-12'), rules.next_due(day('2027-01-11')))
        self.assertEqual(day('2027-01-19'), rules.next_due(day('2027-01-12')))
        self.assertEqual(day('2028-01-04'), rules.next_due(day('2027-12-31')))

    def test_working_days(self):
        self.assertEqual(day('2027-01-20'), rules.after_working_days(day('2027-01-18'), 2))
        self.assertEqual(day('2027-01-26'), rules.after_working_days(day('2027-01-22'), 2))   # over a weekend
        self.assertEqual(day('2027-05-07'), rules.after_working_days(day('2027-04-29'), 2))   # over Easter, 4 May and 6 May


if __name__ == '__main__':
    unittest.main()
