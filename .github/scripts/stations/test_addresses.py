"""The addresses that are written inside every installed app. A failed test here means that phones stop getting new stops.

Never change the names in this file to make a test pass: put the file back where it was."""

import pathlib
import re
import unittest

import kit_for_tests
import releases

REPO = pathlib.Path(kit_for_tests.real_repo())
HERE = pathlib.Path(__file__).resolve().parent
WORKFLOW = next(path for path in (HERE.parent / 'update-stations.yml', HERE.parent.parent / 'workflows' / 'update-stations.yml') if path.is_file())
APP_FILES = (
    'HoloDesign-ver.3/ConfigData/ConfigurationDetails/configuration.xml',
    'HoloDesign-ver.3/ConfigData/Databases/sofbus24.db',
    'HoloDesign-ver.3/ConfigData/Policies/privacy-policy.html',
)
METRO_FILES = 'HoloDesign-ver.3/MetroSchedule/schedule'


class Addresses(unittest.TestCase):

    def test_the_files_of_the_app_are_in_their_places(self):
        for path in APP_FILES:
            with self.subTest(path):
                self.assertTrue((REPO / path).is_file(), 'every installed app reads this path')

    def test_the_metro_timetables_are_in_their_places(self):
        names = [path.name for path in (REPO / METRO_FILES).glob('Station*.xml')]
        self.assertGreater(len(names), 80, 'older versions of the app read these files')

    def test_the_update_writes_to_the_same_places(self):
        self.assertEqual((releases.CONFIG, releases.DATABASE), APP_FILES[:2])

    def test_the_update_works_on_the_branch_master(self):
        self.assertTrue(re.search(r'\bmaster\b', WORKFLOW.read_text()), 'the address holds the name of the branch')


if __name__ == '__main__':
    unittest.main()
