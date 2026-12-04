"""Download replay logs and read their team previews."""

from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def fetch_log(replay_url: str) -> str:
    """Download the plain-text battle log from a replay or log URL."""
    url = urlsplit(replay_url)
    path = url.path.rstrip("/")
    if not path.endswith(".log"):
        path += ".log"

    log_url = url._replace(path=path, fragment="").geturl()
    request = Request(log_url, headers={"User-Agent": "ShowdownReplayAnalyzer/1.0"})
    with urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8")


def parse_player_names(log: str) -> dict[str, str]:
    """Map player IDs to the names recorded before the battle starts."""
    player_names: dict[str, str] = {}

    for line in log.splitlines():
        if line == "|start":
            break
        if not line.startswith("|player|"):
            continue

        fields = line.split("|")
        if len(fields) >= 4:
            player_id, name = fields[2:4]
            if name:
                player_names[player_id] = name

    return player_names


def parse_teams(log: str) -> dict[str, list[str]]:
    """Map each player ID to its team preview species in roster order."""
    rosters: dict[str, list[str]] = {}

    for line in log.splitlines():
        if line == "|start":
            break
        if line == "|clearpoke":
            rosters.clear()
        if not line.startswith("|poke|"):
            continue

        fields = line.split("|")
        if len(fields) >= 4:
            player_id, details = fields[2:4]
            species = details.split(",", 1)[0].strip()
            if species:
                rosters.setdefault(player_id, []).append(species)

    if not rosters:
        raise ValueError("The replay log contains no team preview entries.")

    return rosters
