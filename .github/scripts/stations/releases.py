"""Reads the published databases and their numbers from the git history. Changes nothing.

A database is released by the commit that writes its number into configuration.xml. A database file without its own number is not released yet.
"""

import dataclasses
import datetime
import re
import subprocess
import zoneinfo

ROOT = 'HoloDesign-ver.3/'
CONFIG = ROOT + 'ConfigData/ConfigurationDetails/configuration.xml'
DATABASE = ROOT + 'ConfigData/Databases/sofbus24.db'       # the file the app downloads
DATABASE_COPY = ROOT + 'Database/database/api/sofbus24.db'  # the same file, where the generator writes it
INFORMATION = ROOT + 'Database/info/api/Information.txt'
METRO = ROOT + 'MetroSchedule/properties/metro_coordinates.properties'
TUESDAY = 1   # the day of the schedule in update-stations.yml
SOFIA = zoneinfo.ZoneInfo('Europe/Sofia')
DATA_FILES = (DATABASE, DATABASE_COPY, INFORMATION, METRO)

NUMBER = re.compile(rb'(<NewSofbus24DBVersion>)([0-9]+)(</NewSofbus24DBVersion>)')


class Problem(Exception):
    """Something that stops the run, with a text for people."""


@dataclasses.dataclass
class Release:
    number: int
    commit: str
    day: datetime.date


def today():
    return datetime.datetime.now(SOFIA).date()


def show(day):
    return day.strftime('%d.%m.%Y')


def git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True)
    if done.returncode:
        raise Problem('git %s failed: %s' % (args[0], done.stderr.decode(errors='replace').strip()))
    return done.stdout


def file_at(repo, commit, path):
    return git(repo, 'show', '%s:%s' % (commit, path))


def number_in(config):
    """The number in the text of configuration.xml, or None."""
    found = NUMBER.findall(config)
    return int(found[0][1]) if len(found) == 1 else None


def history(repo):
    """(number, commit) for every commit that changed the number, the newest first."""
    if git(repo, 'rev-parse', '--is-shallow-repository').strip() == b'true':
        raise Problem('this checkout has no full history, so the released version cannot be found')
    commits = git(repo, 'log', '--format=%H', 'HEAD', '--', CONFIG).decode().split()
    number = number_in(file_at(repo, commits[0], CONFIG)) if commits else None
    for commit, before in zip(commits, commits[1:] + [None]):
        number_before = number_in(file_at(repo, before, CONFIG)) if before else None
        if number is not None and number != number_before:
            yield number, commit
        number = number_before


def released(repo):
    """The version that the phones get now."""
    for number, commit in history(repo):
        seconds = int(git(repo, 'show', '-s', '--format=%ct', commit))
        return Release(number, commit, datetime.datetime.fromtimestamp(seconds, SOFIA).date())
    raise Problem('no version number found in the history of ' + CONFIG)


def find(repo, number):
    """The commit that released this number, or None."""
    return next((commit for found, commit in history(repo) if found == number), None)
