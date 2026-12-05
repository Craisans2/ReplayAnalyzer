# Replay Analyzer

Replay Analyzer reads Pokémon Showdown replay logs, counts KOs and faints, and can write the results to Google Sheets.

## Run locally

From the repository root, install the Sheets dependencies with `python3 -m pip install -r requirements.txt`.

Run `python3 replay_analyzer_ui.py` to open the desktop window. Enter a replay link and a Google Sheets destination to analyze and export the replay.

To export, place a Google OAuth desktop client file named `credentials.json` in the repository root. The app saves its OAuth token as `token.json` and the desktop form saves its last attempt as `last_attempt.json` in the same directory. Git ignores all three files.

## Where to find the code

| Path | Responsibility |
| --- | --- |
| `replay_app/analysis/analyzer.py` | Replay analysis used by the desktop window |
| `replay_app/analysis/replay_log.py` | Replay download and parsing of player names and team rosters |
| `replay_app/analysis/battle.py` | Battle event tracking and KO and faint attribution |
| `replay_app/analysis/models.py` | Team and Pokémon statistics data classes |
| `replay_app/desktop.py` | Tkinter form and saved form values |
| `replay_app/sheets_export.py` | Google OAuth, spreadsheet validation, and writing results |
| `replay_app/local_paths.py` | Repository path used for local credentials and saved form values |

## Future improvements
> Multiple replays analyzed at once