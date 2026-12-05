"""Export two replay teams to a Google Sheets tab."""

import os
import re
from urllib.parse import urlsplit

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .analysis.models import Team
from .local_paths import PROJECT_ROOT

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
ROSTER_ROWS = 6
BLOCK_ROWS = 2 * (1 + ROSTER_ROWS)
BLOCK_COLUMNS = 3


def sheets_client():
    """Reuse a local OAuth token or open the browser for desktop consent."""
    token_path = PROJECT_ROOT / "token.json"
    credentials_path = PROJECT_ROOT / "credentials.json"
    credentials = None
    if token_path.is_file():
        credentials = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())

    if not credentials or not credentials.valid:
        if not credentials_path.is_file():
            raise ValueError(
                "Place your Google OAuth desktop client credentials in credentials.json at the repository root."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
        credentials = flow.run_local_server(port=0)

    with open(
        token_path, "w", encoding="utf-8",
        opener=lambda path, flags: os.open(path, flags, 0o600),
    ) as token_file:
        token_file.write(credentials.to_json())

    return build("sheets", "v4", credentials=credentials).spreadsheets()


def spreadsheet_id_from_input(spreadsheet: str) -> str:
    """Accept a standard Google Sheets URL or a bare spreadsheet ID."""
    if re.fullmatch(r"[\w-]+", spreadsheet, re.ASCII):
        return spreadsheet
    url = urlsplit(spreadsheet)
    match = re.match(r"/spreadsheets/d/([\w-]+)(?:/|$)", url.path, re.ASCII)
    if url.scheme == "https" and url.netloc == "docs.google.com" and match:
        return match[1]
    raise ValueError("Enter a Google spreadsheet URL or its spreadsheet ID.")


def column_name(column: int) -> str:
    """Convert a one-based column number to its A1 column name."""
    name = ""
    while column:
        column, letter = divmod(column - 1, 26)
        name = chr(ord("A") + letter) + name
    return name


def parse_starting_cell(cell: str) -> tuple[str, int]:
    """Return the column name and one-based row of a single A1 cell."""
    match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", cell.upper())
    if not match:
        raise ValueError("Enter a starting cell such as A1 or D10.")
    column, row = match.groups()
    return column, int(row)


def export_replay(
    teams: dict[str, Team], spreadsheet: str, tab: str, cell: str
) -> str:
    """Write the replay into the first empty block and return its A1 range."""
    spreadsheet_id = spreadsheet_id_from_input(spreadsheet)
    if not tab:
        raise ValueError("Enter the name of the destination tab.")
    first_column_name, first_row = parse_starting_cell(cell)
    first_column = 0
    for letter in first_column_name:
        first_column = first_column * 26 + ord(letter) - ord("A") + 1
    last_column = first_column + BLOCK_COLUMNS - 1
    last_column_name = column_name(last_column)
    quoted_tab = "'" + tab.replace("'", "''") + "'"

    if len(teams) != 2 or any(len(team.pokemon) > ROSTER_ROWS for team in teams.values()):
        raise ValueError("Sheets export requires two teams with up to six Pokémon each.")
    rows = []
    for team in teams.values():
        rows.append([team.player_name])
        rows.extend(
            [species, stats.kos, stats.faints]
            for species, stats in zip(team.pokemon, team.pokemon_stats)
        )
        rows.extend([] for _ in range(ROSTER_ROWS - len(team.pokemon)))

    sheets = sheets_client()
    spreadsheet_data = sheets.get(
        spreadsheetId=spreadsheet_id,
        fields="sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)))",
    ).execute()
    tabs = {sheet["properties"]["title"]: sheet["properties"]
            for sheet in spreadsheet_data.get("sheets", [])}
    properties = tabs.get(tab)
    if not properties or "gridProperties" not in properties:
        raise ValueError(f"Could not find a grid tab named {tab!r}.")
    grid = properties["gridProperties"]
    row_count = grid["rowCount"]
    column_count = grid["columnCount"]
    if first_column <= column_count and first_row <= row_count:
        read_end_column = column_name(min(last_column, column_count))
        occupied_rows = sheets.values().get(
            spreadsheetId=spreadsheet_id,
            range=f"{quoted_tab}!{first_column_name}{first_row}:{read_end_column}{row_count}",
            valueRenderOption="FORMULA",
        ).execute().get("values", [])
        # An occupied row rules out every candidate block that includes it.
        for row_number, values in enumerate(occupied_rows, start=first_row):
            if row_number >= first_row + BLOCK_ROWS:
                break
            if any(value != "" and value is not None for value in values):
                first_row = row_number + 1

    last_row = first_row + BLOCK_ROWS - 1
    sheet_id = properties["sheetId"]
    requests = []
    for dimension, extra in (("ROWS", last_row - row_count), ("COLUMNS", last_column - column_count)):
        if extra > 0:
            requests.append({
                "appendDimension": {"sheetId": sheet_id, "dimension": dimension, "length": extra}
            })
    requests.append({
        "updateCells": {
            "start": {"sheetId": sheet_id, "rowIndex": first_row - 1, "columnIndex": first_column - 1},
            "rows": [
                {"values": [
                    {"userEnteredValue": {"stringValue" if isinstance(value, str) else "numberValue": value}}
                    for value in row_values
                ]}
                for row_values in rows
            ],
            "fields": "userEnteredValue",
        }
    })
    sheets.batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()
    return f"{quoted_tab}!{first_column_name}{first_row}:{last_column_name}{last_row}"
