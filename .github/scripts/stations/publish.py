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
import re
import sys
import tempfile
import time
import urllib.request

import failure
import gate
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


def look(old, new, limits=True):
    """The gate, for two databases in memory."""
    with tempfile.TemporaryDirectory() as folder:
        paths = [os.path.join(folder, name) for name in ('old.db', 'new.db')]
        for path, content in zip(paths, (old, new)):
            with open(path, 'wb') as file:
                file.write(content)
        return gate.compare(*paths, limits=limits)


def same_data(one, other):
    return look(one, other, limits=False).verdict == gate.NO_CHANGE


def release(target, files, today, steps):
    """The two commits. Gives the new number."""
    repo = target.repo
    if git(repo, 'status', '--porcelain', '--untracked-files=no').strip():
        raise Problem('the checkout has changes that are not committed')
    config = file_at(repo, 'HEAD', CONFIG)
    number = releases.released(repo).number
    if releases.number_in(config) != number:
        raise Problem('configuration.xml has no clear version number')
    message = '[%s] Update Vehicle and Stations' % releases.show(today)

    # An earlier run can have pushed this database already, and stopped before the number.
    if not same_data(file_at(repo, 'HEAD', DATABASE), files[DATABASE]):
        with steps.step('Push the database, without its number'):
            commit_and_push(target, files, message + ' (data)')
    with steps.step('Wait until the public address gives the new database'):
        wait_for_public(target, hashlib.sha256(file_at(repo, 'HEAD', DATABASE)).hexdigest())
    with steps.step('Push the number %d' % (number + 1)):
        commit_and_push(target, {CONFIG: releases.NUMBER.sub(b'\\g<1>%d\\g<3>' % (number + 1), config)}, message)
    return number + 1


def is_unfinished(repo, release):
    """True when a run stopped after it pushed the database and before it pushed the number."""
    return not same_data(file_at(repo, release.commit, DATABASE), file_at(repo, 'HEAD', DATABASE))


def publish(target, folder, today, steps):
    def made(name):
        with open(os.path.join(folder, name), 'rb') as file:
            return file.read()

    day = datetime.date.fromisoformat(made('day.txt').decode())
    if day != today:
        raise Problem('the new database is from %s. Start a new run' % releases.show(day))
    database, now = made('sofbus24.db'), releases.released(target.repo)
    files = {DATABASE: database, DATABASE_COPY: database, INFORMATION: made('Information.txt'), METRO: made('metro_coordinates.properties')}
    with steps.step('Check the new database'):
        result = look(file_at(target.repo, now.commit, DATABASE), database)
    print(gate.report(result), flush=True)
    if not gate.allowed(result):
        return Outcome(1, 'REFUSED', 'Version %d stays.' % now.number, result)
    # After an unfinished run the complete database goes out again, also without a change.
    if result.verdict == gate.NO_CHANGE and not is_unfinished(target.repo, now):
        return Outcome(0, 'Nothing is published, nothing changed', 'Version %d is still right.' % now.number, result)
    number = release(target, files, today, steps)
    return Outcome(0, 'Version %d is published' % number, 'It follows version %d.' % now.number, result)


def restore(target, version, today, steps):
    now = releases.released(target.repo)
    if not re.fullmatch('[0-9]{1,6}', version):
        raise Problem('restore needs the number of a version')
    if int(version) == now.number:
        raise Problem('version %s is the current one' % version)
    with steps.step('Find and check version ' + version):
        commit = releases.find(target.repo, int(version))
        if not commit:
            raise Problem('version %s was never published' % version)
        files = {path: file_at(target.repo, commit, path) for path in (DATABASE, INFORMATION, METRO)}
        files[DATABASE_COPY] = files[DATABASE]
        result = look(file_at(target.repo, now.commit, DATABASE), files[DATABASE], limits=False)
    print(gate.report(result), flush=True)
    if result.verdict == gate.REFUSED:
        return Outcome(1, 'REFUSED, version %s cannot come back' % version, 'The app of today needs a whole database.', result)
    if result.verdict == gate.NO_CHANGE and not is_unfinished(target.repo, now):
        raise Problem('version %s has the same data as the current one' % version)
    number = release(target, files, today, steps)
    return Outcome(0, 'Version %d is published' % number, 'It has the data of version %s again. It follows version %d.' % (version, now.number), result)


def main(mode, folder=None, target=None):
    target = target or Target()
    steps, today = summary.Steps(), releases.today()
    try:
        outcome = publish(target, folder, today, steps) if mode == 'publish' else restore(target, os.environ['VERSION'], today, steps)
    except Problem as problem:
        summary.write('Stopped', [('Problem', str(problem))], steps)
        failure.tell(failure.STOPPED, [str(problem)])
        return 1
    summary.write(outcome.title, [('Text', outcome.text)] + [('Why', reason) for reason in outcome.result.reasons] + gate.facts(outcome.result), steps)
    if outcome.code:
        failure.tell_result(outcome.result)
    return outcome.code


if __name__ == '__main__':
    if sys.argv[1:2] == ['publish'] and len(sys.argv) == 3 or sys.argv[1:] == ['restore']:
        sys.exit(main(*sys.argv[1:]))
    print(__doc__)
    sys.exit(1)
