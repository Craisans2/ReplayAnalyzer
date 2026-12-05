"""Fetch a replay and calculate team and Pokémon statistics."""

from .battle import parse_battle_stats
from .models import Team
from .replay_log import fetch_log, parse_player_names, parse_teams


DEFAULT_REPLAY_URL = "https://replay.pokemonshowdown.com/gen9natdexdraft-2573073789-gs7a4kokx17ol08enjybtsbh9cw7o9hpw.log"
DEFAULT_SUPPRESS_SELF_KO_CREDIT = False
DEFAULT_SUPPRESS_PASSIVE_KO_CREDIT = False


def analyze_replay(
    replay_url: str = DEFAULT_REPLAY_URL,
    *,
    credit_self_kos_to_no_one: bool = DEFAULT_SUPPRESS_SELF_KO_CREDIT,
    credit_passive_kos_to_no_one: bool = DEFAULT_SUPPRESS_PASSIVE_KO_CREDIT,
) -> dict[str, Team]:
    """Fetch the replay and return each team's roster and battle stats."""
    log = fetch_log(replay_url)
    player_names = parse_player_names(log)
    rosters = parse_teams(log)

    teams = {
        player_id: Team(player_names.get(player_id, player_id), pokemon)
        for player_id, pokemon in sorted(rosters.items())
    }
    parse_battle_stats(
        log,
        teams,
        credit_self_kos_to_no_one=credit_self_kos_to_no_one,
        credit_passive_kos_to_no_one=credit_passive_kos_to_no_one,
    )
    return teams
