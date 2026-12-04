from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPLAY_URL = "https://replay.pokemonshowdown.com/gen9natdexdraft-2573073789-gs7a4kokx17ol08enjybtsbh9cw7o9hpw.log"

# Set either option to True to suppress that type of KO credit.
credit_self_kos_to_no_one = False
credit_passive_kos_to_no_one = False

SELF_KO_MOVES = {
    "Explosion", "Final Gambit", "Healing Wish", "Lunar Dance", "Memento",
    "Misty Explosion", "Self-Destruct",
}
ENTRY_HAZARDS = {"Spikes", "Stealth Rock", "Steel Surge", "Toxic Spikes"}
SIDE_DAMAGE = ENTRY_HAZARDS | {
    "G-Max Cannonade", "G-Max Vine Lash", "G-Max Volcalith", "G-Max Wildfire",
}
DELAYED_MOVES = {"Future Sight", "Doom Desire"}
PokemonRef = tuple[str, int]


@dataclass
class PokemonStats:
    kos: int = 0
    faints: int = 0


# Class that describes a player's team, including the player's name and a list of Pokémon species in their team. 
# Additionally, it will contain the stats of each pokemon from the game. 
@dataclass
class Team:
    player_name: str
    pokemon: list[str] = field(default_factory=list)
    pokemon_stats: list[PokemonStats] = field(init=False)

    def __post_init__(self) -> None:
        """Create a set of counters for each Pokémon in roster order."""
        self.pokemon_stats = [PokemonStats() for _ in self.pokemon]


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

        # Read in each player's name and ID. 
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


@dataclass
class BattleMove:
    attacker: PokemonRef | None
    name: str
    target: PokemonRef | None
    first_hit: PokemonRef | None = None
    self_fainted: bool = False


def effect_name(effect: str) -> str:
    """Strip the move or ability prefix from a Showdown effect name."""
    return effect.removeprefix("move: ").removeprefix("ability: ")


def parse_battle_stats(
    log: str,
    teams: dict[str, Team],
    *,
    credit_self_kos_to_no_one: bool = False,
    credit_passive_kos_to_no_one: bool = False,
) -> None:
    """Recalculate KO and faint totals from the replay and store them on each team.

    Track battle slots and nicknames to identify roster members, and remember
    lasting effect sources so they can receive credit after leaving the field.
    The credit options suppress KO awards while preserving faint totals.
    """
    for team in teams.values():
        team.pokemon_stats = [PokemonStats() for _ in team.pokemon]

    active: dict[str, tuple[str, PokemonRef | None]] = {}
    nicknames: dict[tuple[str, str], PokemonRef] = {}
    status_sources: dict[PokemonRef, PokemonRef | None] = {}
    side_sources: dict[tuple[str, str], PokemonRef | None] = {}
    volatile_sources: dict[tuple[PokemonRef, str], PokemonRef | None] = {}
    delayed_sources: dict[tuple[str, str], PokemonRef | None] = {}
    delayed_hit: tuple[PokemonRef, PokemonRef | None] | None = None
    weather_source = None
    switched_in = None
    fainted: set[PokemonRef] = set()
    move: BattleMove | None = None

    def resolve(label: str) -> PokemonRef | None:
        """Find a roster member by active slot or previously seen nickname."""
        slot, _, nickname = label.partition(": ")
        if slot in active and (not nickname or active[slot][0] == nickname):
            return active[slot][1]
        return nicknames.get((slot[:2], nickname))

    def credit_ko(victim: PokemonRef, source: PokemonRef | None) -> None:
        """Award a KO when the source belongs to an opposing team."""
        if source is not None and source[0] != victim[0]:
            teams[source[0]].pokemon_stats[source[1]].kos += 1

    def finish_move() -> None:
        """Award self-KO credit once the move's hit events have been read."""
        if credit_self_kos_to_no_one:
            return
        if move and move.self_fainted and move.attacker is not None:
            credit_ko(move.attacker, move.first_hit or move.target)

    def record_faint(
        victim: PokemonRef,
        source: PokemonRef | None,
        *,
        self_ko: bool = False,
        passive: bool = False,
    ) -> None:
        """Count a faint once and award or defer its associated KO credit."""
        if victim in fainted:
            return
        fainted.add(victim)
        teams[victim[0]].pokemon_stats[victim[1]].faints += 1
        if self_ko and move and move.attacker == victim:
            move.self_fainted = True
        elif not (passive and credit_passive_kos_to_no_one):
            credit_ko(victim, source)

    for line in log.splitlines():
        fields = line.split("|")
        if len(fields) < 2 or fields[0]:
            continue
        event, *args = fields[1:]
        if event in {"move", "turn", "upkeep", "win", "tie", "cant"}:
            finish_move()
            move = None
            delayed_hit = None
            switched_in = None
        if event == "move" and len(args) >= 2:
            attacker = resolve(args[0])
            targets = [resolve(args[2])] if len(args) >= 3 else []
            spread_targets = []
            for arg in args[3:]:
                if arg.startswith("[spread] "):
                    spread_targets.extend(resolve(slot.strip()) for slot in arg[9:].split(","))
            target = next(
                (ref for ref in targets if ref and attacker and ref[0] != attacker[0]), None
            )
            first_hit = next(
                (ref for ref in spread_targets if ref and attacker and ref[0] != attacker[0]),
                None,
            )
            move = BattleMove(attacker, args[1], target, first_hit)
            continue
        if not args:
            continue

        label = args[0]
        slot, _, nickname = label.partition(": ")
        side = slot[:2]
        target = resolve(label)
        source_label = next((arg[5:] for arg in args if arg.startswith("[of] ")), "")
        source = resolve(source_label)
        cause = effect_name(next(
            (arg[7:] for arg in args if arg.startswith("[from] ")), ""
        ))
        attacker = move.attacker if move else None

        if event in {"switch", "drag", "replace"} and len(args) >= 2:
            if side not in teams:
                continue
            species = args[1].split(",", 1)[0]
            if target is None or event == "replace":
                assigned = set(nicknames.values())
                roster = teams[side].pokemon
                candidates = [
                    (side, index) for index, member in enumerate(roster)
                    if member == species and (side, index) not in assigned
                ]
                if not candidates:
                    candidates = [
                        (side, index) for index, member in enumerate(roster)
                        if (side, index) not in assigned
                        and (species.startswith(member + "-") or member.startswith(species + "-"))
                    ]
                target = candidates[0] if candidates else None
            previous = active.get(slot, ("", None))[1]
            if event != "replace" and previous is not None:
                for key in list(volatile_sources):
                    if key[0] == previous:
                        del volatile_sources[key]
            active[slot] = (nickname, target)
            switched_in = target
            if target is not None:
                nicknames[side, nickname] = target
        elif event == "swap" and len(args) >= 2 and args[1].isdigit():
            destination = side + chr(ord("a") + int(args[1]))
            active[slot], active[destination] = (
                active.get(destination, ("", None)), active.get(slot, ("", None))
            )
        elif event in {"-sidestart", "-sideend"} and len(args) >= 2:
            key = (side, effect_name(args[1]))
            if event == "-sidestart":
                side_sources.setdefault(key, source or attacker)
            else:
                side_sources.pop(key, None)
        elif event == "-swapsideconditions" and set(teams) == {"p1", "p2"}:
            side_sources = {
                ("p2" if player == "p1" else "p1", effect): setter
                for (player, effect), setter in side_sources.items()
            }
        elif event == "-weather" and "[upkeep]" not in args:
            weather_source = None if label == "none" else source or attacker
        elif event == "-cureteam":
            for ref in list(status_sources):
                if ref[0] == side:
                    del status_sources[ref]
        elif target is None:
            continue
        elif event == "-status" and len(args) >= 2:
            if cause == "Toxic Spikes" or (
                not cause and args[1] in {"psn", "tox"} and switched_in == target
                and (side, "Toxic Spikes") in side_sources
            ):
                source = side_sources.get((side, "Toxic Spikes"))
            else:
                source = source or (attacker if move and cause in {"", move.name} else None)
            status_sources[target] = source
        elif event == "-curestatus":
            status_sources.pop(target, None)
        elif event in {"-start", "-end"} and len(args) >= 2:
            effect = effect_name(args[1])
            if effect == "perish0":
                record_faint(target, volatile_sources.get((target, "perish3")), passive=True)
            elif effect in DELAYED_MOVES:
                if event == "-start" and move and move.target is not None:
                    target_slot = next(
                        (position for position, (_, ref) in active.items() if ref == move.target),
                        None,
                    )
                    if target_slot is not None:
                        delayed_sources[target_slot, effect] = attacker
                elif event == "-end":
                    delayed_hit = (target, delayed_sources.pop((slot, effect), None))
            elif event == "-start":
                volatile_sources[target, effect] = source or attacker
            else:
                volatile_sources.pop((target, effect), None)
        elif event == "-heal" and len(args) >= 2 and args[1].split()[:1] != ["0"]:
            fainted.discard(target)
        elif event == "-damage" and len(args) >= 2:
            if (not cause and move and attacker and target[0] != attacker[0]
                    and move.first_hit is None):
                move.first_hit = target
            is_delayed_hit = (
                delayed_hit is not None
                and delayed_hit[0] == target
                and cause in DELAYED_MOVES | {""}
            )
            if delayed_hit is not None and is_delayed_hit:
                source = delayed_hit[1]
                delayed_hit = None
            elif cause in {"brn", "psn", "tox"}:
                source = status_sources.get(target, source)
            elif cause in SIDE_DAMAGE:
                source = side_sources.get((side, cause), source)
            elif cause in {"Sandstorm", "Hail"}:
                source = weather_source or source
            elif cause:
                source = volatile_sources.get((target, cause), source)
            else:
                source = source or attacker
            hp, _, _ = args[1].partition(" ")
            if hp.split("/", 1)[0] != "0":
                continue
            record_faint(
                target,
                source,
                self_ko=cause == "Recoil" or (
                    not cause and move is not None and move.name in SELF_KO_MOVES
                ),
                passive=bool(cause) and not is_delayed_hit,
            )
        elif event == "-activate" and len(args) >= 2 and effect_name(args[1]) == "Destiny Bond":
            if attacker is not None:
                record_faint(attacker, target)
        elif event == "faint":
            record_faint(target, None, self_ko=move is not None and move.name in SELF_KO_MOVES)

    finish_move()


def main() -> None:
    """Fetch the configured replay and print each team's roster and battle stats."""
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
    parse_battle_stats(
        log,
        teams,
        credit_self_kos_to_no_one=credit_self_kos_to_no_one,
        credit_passive_kos_to_no_one=credit_passive_kos_to_no_one,
    )

    for player_id, team in teams.items():
        print(f"{team.player_name} ({player_id}): {', '.join(team.pokemon)}")
        for species, stats in zip(team.pokemon, team.pokemon_stats):
            ko_label = "KO" if stats.kos == 1 else "KOs"
            faint_label = "faint" if stats.faints == 1 else "faints"
            print(f"  {species}: {stats.kos} {ko_label}, {stats.faints} {faint_label}")
    print("Teams successfully parsed from the replay log.")
    
    
    
    
if __name__ == "__main__":
    main()
