"""On which days new stops may be published, and when the next update is due.

All dates are dates in Sofia.
"""

import datetime
import zoneinfo

SOFIA = zoneinfo.ZoneInfo('Europe/Sofia')

# An update is due from these days of each month.
DUE_DAYS = (4, 19)

# The transport site hides lines around Christmas and New Year. Both days are included.
CLOSED_FROM = (12, 20)
CLOSED_TO = (1, 7)

# Labour Code of Bulgaria, article 154, paragraph 1. 1 November is a day off only for schools, so it is not here.
FIXED_HOLIDAYS = ((1, 1), (3, 3), (5, 1), (5, 6), (5, 24), (9, 6), (9, 22), (12, 24), (12, 25), (12, 26))

ONE_DAY = datetime.timedelta(days=1)


def today():
    return datetime.datetime.now(SOFIA).date()


def show(day):
    return day.strftime('%d.%m.%Y')


def easter(year):
    """Orthodox Easter Sunday: the Julian date, 13 days later in our calendar. Right for the years 1900 to 2099."""
    d = (19 * (year % 19) + 15) % 30
    e = (2 * (year % 4) + 4 * (year % 7) - d + 34) % 7
    month, day = divmod(d + e + 114, 31)
    return datetime.date(year, month, day + 1) + 13 * ONE_DAY


def holidays(year):
    """All public holidays of a year.

    Article 154, paragraph 2: when a holiday is on Saturday or Sunday, the next working day is free too. This does not count for Easter. The government can also free or swap single days by a decision. Nobody can compute those, so they count as working days here.
    """
    sunday = easter(year)
    fixed = [datetime.date(year, month, day) for month, day in FIXED_HOLIDAYS]
    days = set(fixed) | {sunday - 2 * ONE_DAY, sunday - ONE_DAY, sunday, sunday + ONE_DAY}
    for holiday in fixed:
        if holiday.weekday() >= 5:
            free = holiday
            while free.weekday() >= 5 or free in days:
                free += ONE_DAY
            days.add(free)
    return days


def is_working_day(day):
    return day.weekday() < 5 and day not in holidays(day.year)


def why_closed(day):
    """Why nothing may be published on this day. An empty text means that it may."""
    if (day.month, day.day) >= CLOSED_FROM or (day.month, day.day) <= CLOSED_TO:
        return 'not allowed, holidays (20 December to 7 January)'
    if day in holidays(day.year):
        return 'not allowed, holidays (public holiday)'
    if day.weekday() >= 5:
        return 'not allowed, weekend'
    return ''


def due_since(day):
    """The last day, up to this one, from which an update was due."""
    while day.day not in DUE_DAYS:
        day -= ONE_DAY
    return day


def next_due(day):
    """The first day after this one from which an update is due."""
    day += ONE_DAY
    while day.day not in DUE_DAYS:
        day += ONE_DAY
    return day


def is_due(day, last_done):
    """last_done is the day of the last publish, or of the last check that found no change."""
    return last_done < due_since(day)


def after_working_days(day, count):
    while count:
        day += ONE_DAY
        count -= is_working_day(day)
    return day
