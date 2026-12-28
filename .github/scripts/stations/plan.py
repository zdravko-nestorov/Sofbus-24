#!/usr/bin/env python3
"""The two decisions of the workflow: what this run may do, and if a new database may go out.

Run without parameters it reads EVENT, ACTION, VERSION, GITHUB_TOKEN and GITHUB_REPOSITORY and writes the output "mode": none, test, publish or restore. The jobs that push start only when mode is exactly publish or restore.
"""

import dataclasses
import datetime
import os
import re
import sys
import tempfile

import calendar_rules
import gate
import issue
import releases
import summary

NONE, TEST, PUBLISH, RESTORE = 'none', 'test', 'publish', 'restore'

# Too many lines are missing: the second try comes after this many working days.
SECOND_TRY_AFTER = 2


@dataclasses.dataclass
class State:
    release: releases.Release
    last_done: datetime.date      # the last publish, or the last check that found no change
    unfinished: bool              # the database in the repository is not the one of the released number
    pending: issue.Event = None   # the first refusal because of missing lines, when it still counts


@dataclasses.dataclass
class Plan:
    mode: str
    reason: str
    failed: bool = False          # somebody asked for something that this run does not do


def read_state(repo, events):
    release = releases.released(repo)
    last = events[-1] if events else None
    # A list of missing lines counts only against the version it was compared with.
    pending = last if last and last.kind == issue.LINES_MISSING and last.number == release.number else None
    checks = [event.day for event in events if event.kind == issue.NOTHING_NEW]
    return State(release, max([release.day] + checks), is_unfinished(repo, release), pending)


def is_unfinished(repo, release):
    """True when a run stopped after it pushed the database and before it pushed the number."""
    old, now = (releases.file_at(repo, commit, releases.DATABASE) for commit in (release.commit, 'HEAD'))
    return old != now and not same_data(old, now)


def same_data(one, other):
    with tempfile.TemporaryDirectory() as folder:
        paths = [os.path.join(folder, name) for name in ('one.db', 'other.db')]
        for path, content in zip(paths, (one, other)):
            with open(path, 'wb') as file:
                file.write(content)
        return gate.compare(*paths, limits=False).verdict == gate.NO_CHANGE


def second_try_day(pending):
    return calendar_rules.after_working_days(pending.day, SECOND_TRY_AFTER)


def decide(event, action, today, read, version=''):
    """What this run may do. read() gives the State. It is called only when the answer needs it, so a run in the holidays ends without a question to GitHub."""
    show = calendar_rules.show
    closed = calendar_rules.why_closed(today)
    if event == 'schedule':
        if closed:
            return Plan(NONE, closed)
        state = read()
        if state.pending:
            again = second_try_day(state.pending)
            if today < again:
                return Plan(NONE, 'lines are missing since %s, the second try is on %s or later' % (show(state.pending.day), show(again)))
            return Plan(PUBLISH, 'second try, lines are missing since ' + show(state.pending.day))
        if calendar_rules.is_due(today, state.last_done):
            return Plan(PUBLISH, 'due since ' + show(calendar_rules.due_since(today)))
        if state.unfinished:
            return Plan(PUBLISH, 'the last update was not finished')
        return Plan(NONE, 'nothing due until ' + show(calendar_rules.next_due(today)))
    if event == 'workflow_dispatch':
        if action == 'test':
            return Plan(TEST, 'started by hand, publishes nothing')
        if action == 'publish':
            if closed:
                return Plan(NONE, closed, failed=True)
            read()
            return Plan(PUBLISH, 'started by hand')
        # An older version is a complete database from another day, so the calendar does not matter for it.
        if action == 'restore':
            if not re.fullmatch('[0-9]{1,6}', version or ''):
                return Plan(NONE, 'restore needs the number of a version', failed=True)
            read()
            return Plan(RESTORE, 'started by hand, version ' + version)
    return Plan(NONE, 'unknown choice, nothing is published', failed=True)


GO, NOTHING_NEW, FIRST_REFUSAL, WAIT, REFUSED = 'go', 'nothing-new', 'first-refusal', 'wait', 'refused'


def judge(result, state, today):
    """May this new database go out? Gives one of the five words above, and the reason."""
    show = calendar_rules.show
    if result.verdict == gate.GOOD:
        return GO, 'all checks passed'
    if result.verdict == gate.NO_CHANGE:
        if state.unfinished:
            return GO, 'the last update was not finished, so the complete database goes out again'
        return NOTHING_NEW, 'nothing changed since version %d' % state.release.number
    if result.verdict == gate.ONLY_LINES:
        pending = state.pending
        if not pending or pending.lines != frozenset(result.missing_lines):
            return FIRST_REFUSAL, 'too many lines are missing, first refusal'
        if today < second_try_day(pending):
            return WAIT, 'the same lines are missing since %s, the second try is on %s or later' % (show(pending.day), show(second_try_day(pending)))
        return GO, 'the same lines are missing since %s, so it is a real change' % show(pending.day)
    return REFUSED, 'the checks refused the database'


def from_environment(repo, today):
    """The plan for this run, with the state it needs. Every job that pushes asks again, because hours can be between two jobs."""
    env = os.environ
    found = {}

    def read():
        api = issue.github(env['GITHUB_TOKEN'], env['GITHUB_REPOSITORY'])
        number = issue.find(api, env['GITHUB_REPOSITORY'].split('/')[0])
        found.update(api=api, issue=number, state=read_state(repo, issue.events(api, number)))
        return found['state']

    return decide(env.get('EVENT'), env.get('ACTION'), today, read, env.get('VERSION')), found


def main():
    today = calendar_rules.today()
    steps = summary.Steps()
    try:
        with steps.step('Look at the calendar and the last update'):
            plan, found = from_environment('.', today)
    except releases.Problem as problem:
        plan = Plan(NONE, str(problem), failed=True)
        found = {}
    facts = [('Day', calendar_rules.show(today)), ('This run', plan.mode), ('Reason', plan.reason)]
    if found:
        facts.append(('Published version', '%d, %s' % (found['state'].release.number, calendar_rules.show(found['state'].release.day))))
    summary.output('mode', plan.mode)
    # In a test the page starts with the answer of generate.py, so the plan is only in the log.
    summary.write('Plan: ' + plan.reason, facts, steps, page=plan.mode != TEST)
    return int(plan.failed)


if __name__ == '__main__':
    sys.exit(main())
