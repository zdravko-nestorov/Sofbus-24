"""What a run tells: the page of the run on GitHub, and the values for the next job."""

import contextlib
import os
import time


class Steps:
    """The steps of a run with their times."""

    def __init__(self):
        self.rows = []

    @contextlib.contextmanager
    def step(self, name):
        print('... ' + name, flush=True)
        start, end = time.monotonic(), 'failed'
        try:
            yield
            end = 'done'
        finally:
            seconds = time.monotonic() - start
            self.rows.append((name, end, '%.1f s' % seconds))
            print('    %s after %.1f s' % (end, seconds), flush=True)


def table(head, rows):
    lines = [head, ['---'] * len(head)] + [[str(cell).replace('|', ' ').replace('\n', ' ') for cell in row] for row in rows]
    return '\n'.join('| %s |' % ' | '.join(line) for line in lines)


def write(title, facts, steps, details='', page=True):
    """Print the facts, and add them to the page of the run. details is long text, shown as it is."""
    parts = ['## ' + title]
    if facts:
        parts.append(table(('Fact', 'Value'), facts))
    if steps.rows:
        parts.append(table(('Step', 'Result', 'Time'), steps.rows))
    if details:
        parts.append('```\n%s\n```' % details.replace('`', ' '))
    text = '\n\n'.join(parts) + '\n\n'
    print(text, flush=True)
    if page:
        append('GITHUB_STEP_SUMMARY', text)


def output(name, value):
    print('%s=%s' % (name, value), flush=True)
    append('GITHUB_OUTPUT', '%s=%s\n' % (name, value))


def append(variable, text):
    path = os.environ.get(variable)
    if path:
        with open(path, 'a', encoding='utf-8') as file:
            file.write(text)
