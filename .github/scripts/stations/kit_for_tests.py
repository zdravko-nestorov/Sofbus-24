"""What the tests share: real databases from the git history, and a small server repository in a temporary folder.

The tests need the full history of this repository. When they run from another folder, set STATIONS_REPO to a clone of it."""

import datetime
import functools
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile

import releases

HERE = pathlib.Path(__file__).resolve().parent
OLD, NEW = 161, 162
# The git ids of the database files, not of the commits: they come from the content, so a rewrite of the history does not change them.
DATABASES = {160: '2f90e20d66bd55de3060eacaae2eccdea3c38d2a', 161: '7fb268058e659a4dad74b74301fe1b2f0e862398', 162: '68e4b9dc279f42be3c0a9a1ff60ef8d81c01c7f2'}
# A database from the Christmas holidays. It is a local file and not in the repository.
HOLIDAYS = HERE.parent / 'testdata' / 'holidays-2026-12-28.db'
HOLIDAY_LINES = ['BUS 294', 'BUS 58', 'BUS 68', 'BUS 75', 'BUS 802', 'BUS 803', 'BUS 804', 'BUS 806', 'BUS У1', 'BUS У2', 'TRAM 21', 'TRAM 92']

# Python removes it when the tests end.
TEMP_FOLDER = tempfile.TemporaryDirectory(prefix='stations-tests-')
TEMP = pathlib.Path(TEMP_FOLDER.name)

# The tests do not depend on the git settings of the computer. autocrlf=input is on, because it can change line endings, and the scripts must not.
(TEMP / 'gitconfig').write_text('[core]\n\tautocrlf = input\n[user]\n\tname = Somebody\n\temail = somebody@example.com\n')
os.environ.update(GIT_CONFIG_GLOBAL=str(TEMP / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1')


@functools.cache
def real_repo():
    folder = os.environ.get('STATIONS_REPO')
    if not folder:
        folder = subprocess.run(['git', '-C', str(HERE), 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip()
    if subprocess.run(['git', '-C', folder, 'cat-file', '-e', DATABASES[OLD]], capture_output=True).returncode:
        raise SystemExit('The tests need the full history of the repository with the stops. Use a full clone, or set STATIONS_REPO to one.')
    return folder


@functools.cache
def commit_of(number):
    """The commit that published this version of the database."""
    found = subprocess.run(['git', '-C', real_repo(), 'log', '--format=%H', '--find-object=' + DATABASES[number], '--diff-filter=AM', '--', releases.DATABASE],
                           capture_output=True, text=True, check=True).stdout.split()
    return next(commit for commit in reversed(found) if subprocess.run(['git', '-C', real_repo(), 'rev-parse', '%s:%s' % (commit, releases.DATABASE)],
                                                                       capture_output=True, text=True).stdout.strip() == DATABASES[number])


@functools.cache
def published(number, path=releases.DATABASE):
    """A file as it was in a published version."""
    return releases.file_at(real_repo(), commit_of(number), path)


def database(content, *statements):
    """The path of a new copy of a database, with some SQL run on it."""
    path = pathlib.Path(tempfile.mkdtemp(dir=TEMP)) / 'test.db'
    path.write_bytes(content)
    if statements:
        db = sqlite3.connect(path)
        for statement in statements:
            db.execute(statement)
        db.commit()
        db.close()
    return path


NO_LOOSE_LINKS = 'DELETE FROM SOF_VEST WHERE FK_VEST_STAT_ID NOT IN (SELECT PK_STAT_ID FROM SOF_STAT) OR FK_VEST_VEHI_ID NOT IN (SELECT PK_VEHI_ID FROM SOF_VEHI)'


# Version 162 has the same stop twice in a row on two lines. The generator does not make such a database any more.
NO_STOP_TWICE = ('DELETE FROM SOF_VEST WHERE PK_VEST_ID IN (SELECT b.PK_VEST_ID FROM SOF_VEST a JOIN SOF_VEST b ON b.PK_VEST_ID = a.PK_VEST_ID + 1'
                 ' AND a.FK_VEST_VEHI_ID = b.FK_VEST_VEHI_ID AND a.FK_VEST_STAT_ID = b.FK_VEST_STAT_ID AND a.VEST_DIRECTION = b.VEST_DIRECTION)')


@functools.cache
def made():
    """Version 162 as the generator makes it today."""
    return database(published(NEW), NO_STOP_TWICE).read_bytes()


def without_lines(count, kind=1):
    """SQL that removes some lines of one type, and what belongs to them."""
    return ('DELETE FROM SOF_VEHI WHERE PK_VEHI_ID IN (SELECT PK_VEHI_ID FROM SOF_VEHI WHERE VEHI_SKGT_TYPE = %d ORDER BY PK_VEHI_ID LIMIT %d)' % (kind, count), NO_LOOSE_LINKS)


def changed(name='NEW NAME', *statements):
    """The content of a good new database that is a little different from version 162."""
    return database(made(), "UPDATE SOF_STAT SET STAT_NAME = '%s' WHERE PK_STAT_ID = 5" % name, *statements).read_bytes()


class FakeGitHub:
    """One issue with its comments."""

    def __init__(self, title='Stops updates (automatic)', author='owner', kind='User'):
        self.issues = [{'number': 7, 'title': title, 'user': {'login': author, 'type': kind}}]
        self.comments = []

    def write(self, body, author='github-actions[bot]', kind='Bot'):
        self.comments.append({'body': body, 'user': {'login': author, 'type': kind}})

    def __call__(self, method, path, body=None):
        if method == 'POST' and path == 'issues/7/comments':
            return self.write(body['body'])
        rows = {'issues': self.issues, 'issues/7/comments': self.comments}[path.split('?')[0]]
        page = int(path.rsplit('&page=', 1)[-1].rsplit('?page=', 1)[-1])
        return rows[(page - 1) * 100:page * 100]


def run(folder, *command, **env):
    return subprocess.run(command, cwd=folder, check=True, capture_output=True, env={**os.environ, **env}).stdout


class Server:
    """A bare repository with versions 160, 161 and 162. After a push the "public address" is a local file with the database from master."""

    template = None

    def __init__(self, crlf=False):
        self.folder = pathlib.Path(tempfile.mkdtemp(dir=TEMP))
        self.git_folder = self.folder / 'server.git'
        self.public = self.folder / 'public.db'
        self.public.write_bytes(made())
        if not Server.template:
            Server.template = self.build()
        shutil.copytree(Server.template, self.git_folder)
        if crlf:
            seed = self.checkout()
            path = seed / releases.CONFIG
            path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
            run(seed, 'git', '-c', 'core.autocrlf=false', 'commit', '-qam', 'Windows line endings')
            run(seed, 'git', 'push', '-q')
        self.first = len(self.commits())
        self.hook('post-receive', 'git show master:%s > "%s"' % (releases.DATABASE, self.public))

    @staticmethod
    def build():
        bare, seed = TEMP / 'template.git', TEMP / 'seed'
        run(TEMP, 'git', 'init', '-q', '--bare', '-b', 'master', str(bare))
        run(TEMP, 'git', 'clone', '-q', str(bare), str(seed))
        for number, date in ((160, '2026-10-31'), (161, '2026-11-20'), (162, '2026-12-19')):
            for path in (releases.CONFIG, *releases.DATA_FILES):
                (seed / path).parent.mkdir(parents=True, exist_ok=True)
                (seed / path).write_bytes(made() if number == NEW and path in (releases.DATABASE, releases.DATABASE_COPY) else published(number, path))
            when = date + 'T12:00:00+0200'
            run(seed, 'git', 'add', '.')
            run(seed, 'git', 'commit', '-qm', 'Version %d' % number, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when)
        # A change of another value in the same file releases no stops.
        (seed / releases.CONFIG).write_bytes(published(162, releases.CONFIG).replace(b'<NewVersionCode>57', b'<NewVersionCode>58'))
        run(seed, 'git', 'commit', '-qam', 'Another app version', GIT_COMMITTER_DATE='2026-12-20T12:00:00+0200')
        run(seed, 'git', 'push', '-q', 'origin', 'HEAD:master')
        return bare

    def hook(self, name, script):
        path = self.git_folder / 'hooks' / name
        path.write_text('#!/bin/sh\n%s\n' % script)
        path.chmod(0o755)

    def no_hook(self, name):
        self.hook(name, 'exit 0')

    def checkout(self):
        folder = pathlib.Path(tempfile.mkdtemp(dir=self.folder)) / 'checkout'
        run(self.folder, 'git', 'clone', '-q', str(self.git_folder), str(folder))
        return folder

    def somebody_pushes(self):
        folder = self.checkout()
        (folder / 'other.txt').write_text('from somebody else')
        run(folder, 'git', 'add', '.')
        run(folder, 'git', 'commit', '-qm', 'Something else')
        run(folder, 'git', 'push', '-q')

    def commits(self):
        return run(self.git_folder, 'git', 'log', '--reverse', '--format=%H', 'master').decode().split()

    def log(self):
        """(subject, author, changed files) of every commit since the start of the test, the oldest first."""
        def show(commit):
            subject, author = run(self.git_folder, 'git', 'show', '-s', '--format=%s%n%an', commit).decode().splitlines()
            return subject, author, sorted(run(self.git_folder, 'git', 'diff', '--name-only', commit + '~1', commit).decode().split())
        return [show(commit) for commit in self.commits()[self.first:]]

    def file(self, path, commit='master'):
        return releases.file_at(self.git_folder, commit, path)

    def number(self):
        return releases.number_in(self.file(releases.CONFIG))


def day(text):
    return datetime.date.fromisoformat(text)
