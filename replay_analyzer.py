from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPLAY_URL = "https://replay.pokemonshowdown.com/gen9natdexdraft-2573073789-gs7a4kokx17ol08enjybtsbh9cw7o9hpw.log"

# Class that describes a player's team, including the player's name and a list of Pokémon species in their team. 
# Additionally, it will contain the stats of each pokemon from the game. 
@dataclass
class Team:
    player_name: str
    pokemon: list[str] = field(default_factory=list)

# Obtains the log file from the given URL.
def fetch_log(replay_url: str) -> str:
    url = urlsplit(replay_url)
    path = url.path.rstrip("/")
    if not path.endswith(".log"):
        path += ".log"

    log_url = url._replace(path=path, fragment="").geturl()
    request = Request(log_url, headers={"User-Agent": "ShowdownReplayAnalyzer/1.0"})
    with urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8")

# Gets the names of the players and their IDs from the log file. It returns a dictionary mapping player IDs to their respective names.
def parse_player_names(log: str) -> dict[str, str]:
    player_names: dict[str, str] = {}

    for line in log.splitlines():
        if line == "|start":
            break
        if not line.startswith("|player|"):
            continue

        # Read in each player's name and ID. 
        fields = line.split("|")
        if len(fields) >= 4:
            player_id, name = fields[2:4]
            if name:
                player_names[player_id] = name

    return player_names

# Parses the log file to extract the teams of each player. It returns a dictionary mapping player IDs to their respective Team objects.
def parse_teams(log: str) -> dict[str, list[str]]:
    rosters: dict[str, list[str]] = {}

    for line in log.splitlines():
        if line == "|start":
            break
        if line == "|clearpoke":
            rosters.clear()
        if not line.startswith("|poke|"):
            continue

        # Read in each pokemon for each team. 
        fields = line.split("|")
        if len(fields) >= 4:
            player_id, details = fields[2:4]
            species = details.split(",", 1)[0].strip()
            if species:
                rosters.setdefault(player_id, []).append(species)

    if not rosters:
        raise ValueError("The replay log contains no team preview entries.")

    return rosters


def main() -> None:
    try:
        log = fetch_log(REPLAY_URL)
        player_names = parse_player_names(log)
        rosters = parse_teams(log)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not read replay teams: {error}") from error

    teams = {
        player_id: Team(player_names.get(player_id, player_id), pokemon)
        for player_id, pokemon in sorted(rosters.items())
    }

    for player_id, team in teams.items():
        print(f"{team.player_name} ({player_id}): {', '.join(team.pokemon)}")
    print("Teams successfully parsed from the replay log.")
    
    
    
    
if __name__ == "__main__":
    main()