"""The open issue that tells about every update, and keeps what the next run must know.

A comment of the workflow starts with a hidden line of JSON. Everybody can comment on a public issue, so only comments of the workflow itself are read.
"""

import dataclasses
import datetime
import json
import urllib.error
import urllib.request

import releases

TITLE = 'Stops updates (automatic)'
BOT = 'github-actions[bot]'
START, END = '<!-- stations-update ', ' -->'

PUBLISHED, RESTORED, NOTHING_NEW, LINES_MISSING = 'published', 'restored', 'no-change', 'lines-missing'


@dataclasses.dataclass
class Event:
    kind: str
    day: datetime.date
    number: int              # the released version when the comment was written
    lines: frozenset         # the missing lines, only for LINES_MISSING


def github(token, repository, server='https://api.github.com'):
    """The function that talks to GitHub. The tests use their own."""
    def api(method, path, body=None):
        request = urllib.request.Request('%s/repos/%s/%s' % (server, repository, path), method=method,
                                         data=json.dumps(body).encode() if body else None,
                                         headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                                                  'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'update-stations'})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.load(answer)
        except (urllib.error.URLError, OSError) as error:
            raise releases.Problem('GitHub did not answer %s %s: %s' % (method, path.split('?')[0], error))
    return api


def pages(api, path):
    number = 1
    while True:
        page = api('GET', '%s%sper_page=100&page=%d' % (path, '&' if '?' in path else '?', number))
        yield from page
        if len(page) < 100:
            return
        number += 1


def is_bot(user):
    return bool(user) and user.get('login') == BOT and user.get('type') == 'Bot'


def find(api, owner):
    """The number of the issue. Only an issue of the owner or of the workflow counts."""
    for found in pages(api, 'issues?state=open&sort=created&direction=asc'):
        author = found.get('user') or {}
        if found['title'] == TITLE and 'pull_request' not in found and (author.get('login') == owner or is_bot(author)):
            return found['number']
    raise releases.Problem('there is no open issue "%s" by %s. Open it, then start again' % (TITLE, owner))


def events(api, number):
    """What the workflow wrote in the issue, the oldest first."""
    found = []
    for comment in pages(api, 'issues/%d/comments' % number):
        event = parse(comment.get('body') or '') if is_bot(comment.get('user')) else None
        if event:
            found.append(event)
    return found


def parse(body):
    first = body.split('\n', 1)[0].strip()
    if not first.startswith(START) or not first.endswith(END):
        return None
    try:
        data = json.loads(first[len(START):-len(END)])
        return Event(str(data['kind']), datetime.date.fromisoformat(data['day']), int(data['number']), frozenset(data.get('lines', ())))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def comment(api, number, event, text):
    data = {'kind': event.kind, 'day': event.day.isoformat(), 'number': event.number}
    if event.lines:
        data['lines'] = sorted(event.lines)
    # Without < and > the text of a line can never close the hidden part.
    hidden = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
    api('POST', 'issues/%d/comments' % number, {'body': '%s%s%s\n%s\n' % (START, hidden, END, text)})
