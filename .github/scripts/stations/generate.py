#!/usr/bin/env python3
"""Make a new database and let the gate look at it. Publishes nothing.

Usage: generate.py OUT

Run it from the root of the repository. OUT gets the new files, the logs of the generator and the report of the gate. MODE=publish: a database that only misses too many lines is no error here, because publish.py decides about the second try. With every other MODE it is an error.
"""

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

import calendar_rules
import gate
import releases
import summary

FOLDER = releases.ROOT + 'Database'
MAIN = 'bg.znestorov.sofbus24.apidb.main.RetrieveDatabaseInfoMain'
SECONDS = 360   # a normal run takes about 100 seconds
PAUSE = 60      # before the second try


def compile_generator(repo, classes):
    """The old sources are in windows-1251."""
    sources = glob.glob('src/bg/znestorov/sofbus24/apidb/**/*.java', root_dir=os.path.join(repo, FOLDER), recursive=True)
    done = subprocess.run(['javac', '-encoding', 'windows-1251', '-nowarn', '-d', classes, '-cp', 'lib/*', '-sourcepath', 'src', *sources],
                          cwd=os.path.join(repo, FOLDER), capture_output=True, text=True)
    if done.returncode:
        raise releases.Problem('the generator does not compile: ' + done.stderr[-2000:])


def run_generator(repo, classes, log):
    """Gives the reason when it did not work. No reason does not mean that the data is good: the generator goes on after an error and still ends with 0."""
    # Without this folder, which git ignores, the generator logs nothing.
    os.makedirs(os.path.join(repo, FOLDER, 'log'), exist_ok=True)
    # sqlite.purejava: the driver is from 2008, do not load its old Linux library.
    command = ['java', '-Dsqlite.purejava=true', '-Dfile.encoding=UTF-8', '-Duser.timezone=Europe/Sofia', '-cp', classes + os.pathsep + 'lib/*', MAIN]
    with open(log, 'wb') as file:
        try:
            done = subprocess.run(command, cwd=os.path.join(repo, FOLDER), stdout=file, stderr=subprocess.STDOUT, timeout=SECONDS)
        except subprocess.TimeoutExpired:
            return 'the generator did not finish in %d seconds' % SECONDS
    return 'the generator stopped with exit code %d' % done.returncode if done.returncode else ''


def check(repo, old, trouble):
    if trouble:
        return gate.Result(gate.REFUSED, [trouble])
    made, copy = (os.path.join(repo, path) for path in (releases.DATABASE_COPY, releases.DATABASE))
    if not os.path.isfile(made) or read(made) != read(copy):
        return gate.Result(gate.REFUSED, ['the generator did not copy the new database to ConfigData'])
    return gate.compare(old, made)


def read(path):
    with open(path, 'rb') as file:
        return file.read()


def make(repo, out, steps):
    """At most two tries. Missing lines are no reason for the second one: they have their own rule."""
    with tempfile.TemporaryDirectory() as work:
        old = os.path.join(work, 'old.db')
        with open(old, 'wb') as file:
            file.write(releases.file_at(repo, releases.released(repo).commit, releases.DATABASE))
        with steps.step('Compile the generator'):
            compile_generator(repo, work)
        for attempt in (1, 2):
            with steps.step('Ask the transport site, try %d' % attempt):
                trouble = run_generator(repo, work, os.path.join(out, 'generator-%d.log' % attempt))
            with steps.step('Check the new database, try %d' % attempt):
                result = check(repo, old, trouble)
            if result.verdict != gate.REFUSED or attempt == 2:
                return result
            print(gate.report(result), flush=True)
            time.sleep(PAUSE)


def main(out):
    os.makedirs(out, exist_ok=True)
    steps = summary.Steps()
    today = calendar_rules.today()
    try:
        result = make('.', out, steps)
    except releases.Problem as problem:
        result = gate.Result(gate.REFUSED, [str(problem)])
    report = gate.report(result)
    with open(os.path.join(out, 'gate.txt'), 'w', encoding='utf-8') as file:
        file.write(report + '\n')
    for path in (releases.DATABASE_COPY, releases.INFORMATION, releases.METRO):
        if os.path.isfile(path):
            shutil.copy(path, out)
    with open(os.path.join(out, 'day.txt'), 'w') as file:
        file.write(today.isoformat())

    good = result.verdict in (gate.GOOD, gate.NO_CHANGE)
    title = 'New database: ' + ('good' if good else 'REFUSED') + (', nothing changed' if result.verdict == gate.NO_CHANGE else '')
    facts = [('Day', calendar_rules.show(today)), ('Result of the checks', result.verdict)]
    facts += [('Reason', reason) for reason in result.reasons] + gate.facts(result)
    summary.write(title, facts, steps, report)
    return 0 if good or (result.verdict == gate.ONLY_LINES and os.environ.get('MODE') == 'publish') else 1


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1]))
