#!/usr/bin/env python3
"""Publish a new database, or an earlier one again.

Usage: publish.py publish FOLDER     FOLDER is what generate.py made
       publish.py restore            VERSION tells which one

Run it from the root of a checkout with the full history.

A phone loads a new database when it sees a higher number in configuration.xml. The public address can give an old copy of a file for up to 5 minutes, each file on its own. So the database and its number go out in two commits, the number last, and between them this script waits until the public address gives the new file. When it stops between the two, no phone loads anything new, and the next run ends the work.

A push is never forced. If somebody else pushed meanwhile, git refuses it and the run stops.
"""

import dataclasses
import datetime
import hashlib
import http.client
import os
import sys
import tempfile
import time
import urllib.request

import calendar_rules
import gate
import issue
import plan
import releases
import summary
from releases import CONFIG, DATABASE, DATABASE_COPY, INFORMATION, METRO, Problem, file_at, git

AUTHOR = ('-c', 'user.name=github-actions[bot]', '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com')


@dataclasses.dataclass
class Target:
    repo: str = '.'
    remote: str = 'origin'
    branch: str = 'master'
    public: str = 'https://raw.githubusercontent.com/zdravko-nestorov/Sofbus-24/master/' + DATABASE
    gap: float = 310      # seconds between the two looks at the public address: more than 5 minutes
    limit: float = 1200   # seconds until it gives up
    pause: float = 20     # seconds between two downloads


@dataclasses.dataclass
class Outcome:
    code: int
    title: str
    text: str
    result: gate.Result
    event: issue.Event = None


def public_sha(address):
    """Asks like a phone does, without a word about caches."""
    try:
        with urllib.request.urlopen(address, timeout=60) as answer:
            return hashlib.sha256(answer.read()).hexdigest()
    except (OSError, http.client.HTTPException) as error:
        print('    the public address did not answer: %s' % error, flush=True)
        return None


def wait_for_public(target, sha, clock=time):
    """Ends when the public address gave this file twice, more than target.gap seconds apart, and nothing else between."""
    start, first = clock.monotonic(), None
    while True:
        before = clock.monotonic()
        if public_sha(target.public) != sha:
            first = None
        elif first is None:
            first = clock.monotonic()
        elif before - first > target.gap:
            return
        if clock.monotonic() - start > target.limit:
            raise Problem('the public address did not give the new database for long enough in %d minutes. The number is not published' % (target.limit / 60))
        clock.sleep(target.pause)


def commit_and_push(target, files, message):
    for path, content in files.items():
        with open(os.path.join(target.repo, path), 'wb') as file:
            file.write(content)
    git(target.repo, 'add', '--', *files)
    git(target.repo, *AUTHOR, 'commit', '--quiet', '-m', message)
    changed = set(git(target.repo, 'diff', '--name-only', 'HEAD~1', 'HEAD').decode().split())
    if not changed or not changed <= set(files):
        raise Problem('the commit has other files than expected, it is not pushed: %s' % sorted(changed))
    try:
        git(target.repo, 'push', '--quiet', target.remote, 'HEAD:refs/heads/' + target.branch)
    except Problem as problem:
        raise Problem('the push was refused, maybe somebody else pushed meanwhile. Nothing was overwritten. %s' % problem)


def release(target, files, today, steps):
    """The two commits. Gives the new number."""
    repo = target.repo
    if git(repo, 'status', '--porcelain', '--untracked-files=no').strip():
        raise Problem('the checkout has changes that are not committed')
    config = file_at(repo, 'HEAD', CONFIG)
    number = releases.released(repo).number
    if releases.number_in(config) != number:
        raise Problem('configuration.xml has no clear version number')
    message = '[%s] Update Vehicle and Stations' % calendar_rules.show(today)

    # An earlier run can have pushed this database already, and stopped before the number.
    if not plan.same_data(file_at(repo, 'HEAD', DATABASE), files[DATABASE]):
        with steps.step('Push the database, without its number'):
            commit_and_push(target, files, message + ' (data)')
    with steps.step('Wait until the public address gives the new database'):
        wait_for_public(target, hashlib.sha256(file_at(repo, 'HEAD', DATABASE)).hexdigest())
    with steps.step('Push the number %d' % (number + 1)):
        commit_and_push(target, {CONFIG: releases.NUMBER.sub(b'\\g<1>%d\\g<3>' % (number + 1), config)}, message)
    return number + 1


def compare(repo, commit, new, limits=True):
    """The gate, with the released database as the old one. A database without a number never counts as the old one."""
    with tempfile.TemporaryDirectory() as folder:
        paths = [os.path.join(folder, name) for name in ('old.db', 'new.db')]
        for path, content in zip(paths, (file_at(repo, commit, DATABASE), new)):
            with open(path, 'wb') as file:
                file.write(content)
        return gate.compare(*paths, limits=limits)


def publish(target, folder, state, today, steps):
    def made(name):
        with open(os.path.join(folder, name), 'rb') as file:
            return file.read()

    day = datetime.date.fromisoformat(made('day.txt').decode())
    if day != today:
        raise Problem('the new database is from %s. Start a new run' % calendar_rules.show(day))
    database = made('sofbus24.db')
    files = {DATABASE: database, DATABASE_COPY: database, INFORMATION: made('Information.txt'), METRO: made('metro_coordinates.properties')}
    number = state.release.number
    with steps.step('Check the new database'):
        result = compare(target.repo, state.release.commit, database)
        verdict, reason = plan.judge(result, state, today)
    print(gate.report(result), flush=True)

    if verdict == plan.GO:
        number = release(target, files, today, steps)
        return Outcome(0, 'Version %d is published' % number, 'It follows version %d. Reason: %s.' % (number - 1, reason), result,
                       issue.Event(issue.PUBLISHED, today, number, frozenset()))
    if verdict == plan.NOTHING_NEW:
        return Outcome(0, 'Nothing is published, nothing changed', 'Version %d is still right.' % number, result,
                       issue.Event(issue.NOTHING_NEW, today, number, frozenset()))
    if verdict == plan.FIRST_REFUSAL:
        event = issue.Event(issue.LINES_MISSING, today, number, frozenset(result.missing_lines))
        text = ('Too many lines are missing against version %d. The second try is on %s or later. If the same lines are missing then, it is a real change and the new database is published. If they are back, the complete database is published.'
                % (number, calendar_rules.show(plan.second_try_day(event))))
        return Outcome(1, 'REFUSED, too many lines are missing', text, result, event)
    return Outcome(1, 'REFUSED', reason, result)


def restore(target, version, state, today, steps):
    current = state.release.number
    if version == current:
        raise Problem('version %d is the current one' % version)
    with steps.step('Find and check version %d' % version):
        commit = releases.find(target.repo, version)
        if not commit:
            raise Problem('version %d was never published' % version)
        files = {path: file_at(target.repo, commit, path) for path in (DATABASE, INFORMATION, METRO)}
        files[DATABASE_COPY] = files[DATABASE]
        result = compare(target.repo, state.release.commit, files[DATABASE], limits=False)
    print(gate.report(result), flush=True)
    if result.verdict == gate.REFUSED:
        return Outcome(1, 'REFUSED, version %d cannot come back' % version, 'The app of today needs a whole database.', result)
    if result.verdict == gate.NO_CHANGE and not state.unfinished:
        return Outcome(1, 'REFUSED, version %d has the same data as the current one' % version, 'Nothing would change.', result)
    number = release(target, files, today, steps)
    return Outcome(0, 'Version %d is published' % number, 'It has the data of version %d again. It follows version %d.' % (version, current), result,
                   issue.Event(issue.RESTORED, today, number, frozenset()))


def main(mode, folder=None, target=None):
    target = target or Target()
    steps, today = summary.Steps(), calendar_rules.today()
    title, facts, code = 'Stopped', [], 1
    try:
        with steps.step('Look at the calendar and the last update'):
            now, found = plan.from_environment(target.repo, today)
        # Hours can be between the first job and this one, so the plan of now counts.
        if now.mode != mode:
            title, facts, code = 'Nothing is published', [('Reason', now.reason)], int(now.failed)
        else:
            if mode == plan.PUBLISH:
                outcome = publish(target, folder, found['state'], today, steps)
            else:
                outcome = restore(target, int(os.environ['VERSION']), found['state'], today, steps)
            title, code = outcome.title, outcome.code
            facts = [('Why', reason) for reason in outcome.result.reasons] + gate.facts(outcome.result)
            if outcome.event:
                with steps.step('Write into the issue'):
                    issue.comment(found['api'], found['issue'], outcome.event,
                                  '**%s**\n\n%s\n\n%s' % (title, outcome.text, summary.table(('What', 'Old and new'), facts)))
            facts.insert(0, ('Text', outcome.text))
    except Problem as problem:
        facts.insert(0, ('Problem', str(problem)))
        code = 1
    summary.write(title, facts, steps)
    return code


if __name__ == '__main__':
    if sys.argv[1:2] == [plan.PUBLISH] and len(sys.argv) == 3 or sys.argv[1:] == [plan.RESTORE]:
        sys.exit(main(*sys.argv[1:]))
    print(__doc__)
    sys.exit(1)
