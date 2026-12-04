"""Analyze a Pokémon Showdown replay from the console."""

from battle import parse_battle_stats
from models import Team
from replay_log import fetch_log, parse_player_names, parse_teams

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


def read_input(prompt: str) -> str:
    """Treat end-of-input as a blank response for redirected input."""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def prompt_bool(question: str, default: bool) -> bool:
    default_label = "yes" if default else "no"
    while True:
        answer = read_input(f"{question} (yes/no, Enter for {default_label}) ").lower()
        if not answer:
            return default
        if answer in {"y", "yes", "true"}:
            return True
        if answer in {"n", "no", "false"}:
            return False
        print("Enter yes or no, or press Enter for the default.")


def main() -> None:
    """Read optional replay settings and print each team's results."""
    replay_url = read_input("Replay URL (Enter for the default replay) ") or DEFAULT_REPLAY_URL
    suppress_self_kos = prompt_bool(
        "Suppress self-KO credit?", DEFAULT_SUPPRESS_SELF_KO_CREDIT
    )
    suppress_passive_kos = prompt_bool(
        "Suppress passive KO credit?", DEFAULT_SUPPRESS_PASSIVE_KO_CREDIT
    )

    try:
        teams = analyze_replay(
            replay_url,
            credit_self_kos_to_no_one=suppress_self_kos,
            credit_passive_kos_to_no_one=suppress_passive_kos,
        )
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not read replay teams: {error}") from error

    for player_id, team in teams.items():
        print(f"{team.player_name} ({player_id}): {', '.join(team.pokemon)}")
        for species, stats in zip(team.pokemon, team.pokemon_stats):
            ko_label = "KO" if stats.kos == 1 else "KOs"
            faint_label = "faint" if stats.faints == 1 else "faints"
            print(f"  {species}: {stats.kos} {ko_label}, {stats.faints} {faint_label}")
    print("Teams successfully parsed from the replay log.")


if __name__ == "__main__":
    main()
