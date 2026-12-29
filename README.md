# Sofbus 24: Stops and lines

[![Update stations](https://github.com/zdravko-nestorov/Sofbus-24/actions/workflows/update-stations.yml/badge.svg?branch=master)](https://github.com/zdravko-nestorov/Sofbus-24/actions/workflows/update-stations.yml)

**На български:** Оттук приложението [Софбус 24](https://play.google.com/store/apps/details?id=bg.znestorov.sofbus24.main) взима новите спирки и линии на градския транспорт в София. Липсва спирка или линия? Пишете на sofbus24@gmail.com с номера ѝ.

This repository holds the stops and lines of public transport in Sofia for the free Android app [Sofbus 24](https://play.google.com/store/apps/details?id=bg.znestorov.sofbus24.main), and the program that collects them. The code of the app is in [Sofbus-24-GitHub](https://github.com/zdravko-nestorov/Sofbus-24-GitHub).

## These paths must not move

Every installed app downloads its files straight from the `master` branch of this repository. A change there reaches people without a new version of the app. All paths start with `HoloDesign-ver.3/`:

| Path | What it is |
|---|---|
| `ConfigData/ConfigurationDetails/configuration.xml` | The numbers of the newest stops database and of the newest app version |
| `ConfigData/Databases/sofbus24.db` | The stops and lines, an SQLite database |
| `MetroSchedule/schedule/Station*.xml` | The metro timetable, one file for each station. Older versions of the app read it |
| `ConfigData/Policies/privacy-policy.html` | The privacy policy that Huawei AppGallery shows |

## The weekly update

The workflow [Update stations](.github/workflows/update-stations.yml) looks every working day if an update is due. That is once a week, from Tuesday.

1. The generator reads all lines and stops from the website of the operator and makes a new database.
2. A check compares it with the published one. It refuses the new one when too much is missing or changed.
3. The new database is pushed first.
4. A few minutes later its new number is pushed in `configuration.xml`, and the apps start to download it.
5. The result is written in the issue [Stops updates (automatic)](https://github.com/zdravko-nestorov/Sofbus-24/issues/18).

**It does not publish** on weekends, on public holidays and from 20 December to 7 January, because lines that do not run then are missing from the website. It also publishes nothing when the data is the same or the check refuses it. The old database then stays.

## Run it yourself

You need Python 3, Java 17 and a full clone, because the scripts read older databases from the git history. Neither command publishes anything.

```bash
git clone https://github.com/zdravko-nestorov/Sofbus-24.git
cd Sofbus-24

# the tests of the scripts, about 2 minutes
python3 -B -m unittest discover -s .github/scripts/stations

# a new database and its check, about 2 minutes
MODE=test python3 .github/scripts/stations/generate.py ../new-stations
```

The second command asks the live website of the operator, so please do not run it often. Its result is in `../new-stations`. It also changes four data files in your clone: do not commit them. On a holiday the check normally refuses the new database, because lines are missing.

## Folders

| Path | What is inside |
|---|---|
| `.github/scripts/stations/` | The scripts of the update and their tests. Each one says at its top what it does |
| `HoloDesign-ver.3/ConfigData/`, `MetroSchedule/` | The files that the apps download |
| `HoloDesign-ver.3/Database/` | The generator, in Java |
| `HoloDesign-ver.3/`, the other folders | The code of app versions 2.x and its libraries. Kept as history, not developed |
| `GooglePlay-ver.2/` | The code of app versions 1.x, up to 1.18. Kept as history |
| `TU-Sofia-ver.1/` | The first version, 1.0. Kept as history |

## Data and credit

The stops and lines come from the public website of the Sofia Urban Mobility Centre (Център за градска мобилност), [sofiatraffic.bg](https://www.sofiatraffic.bg). Its official open data, together with Sofia Municipality (Столична община), is on [its page for open data](https://www.sofiatraffic.bg/bg/info-center/gtfs-danni) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

**Sofbus 24 is not an official app.** It is not connected with the Sofia Urban Mobility Centre, Sofia Municipality or any other public body.

## Questions and changes

A wrong or missing stop: write to sofbus24@gmail.com with its number and the line. A change in the scripts: open a small pull request from a fresh fork of `master`, and run the tests first. Please do not change the database by hand, the workflow makes it.

The code is public to read and to send improvements. There is no licence to reuse it. Would you like to use a part of it? Write to sofbus24@gmail.com and ask.
