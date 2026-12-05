"""Attribute KOs and faints from Pokémon Showdown battle events."""

from dataclasses import dataclass

from .models import PokemonStats, Team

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

    tracker = _BattleTracker(teams, credit_self_kos_to_no_one, credit_passive_kos_to_no_one)
    tracker.parse(log)


class _BattleTracker:
    def __init__(
        self,
        teams: dict[str, Team],
        credit_self_kos_to_no_one: bool,
        credit_passive_kos_to_no_one: bool,
    ) -> None:
        self.teams = teams
        self.credit_self_kos_to_no_one = credit_self_kos_to_no_one
        self.credit_passive_kos_to_no_one = credit_passive_kos_to_no_one
        self.active: dict[str, tuple[str, PokemonRef | None]] = {}
        self.nicknames: dict[tuple[str, str], PokemonRef] = {}
        self.status_sources: dict[PokemonRef, PokemonRef | None] = {}
        self.side_sources: dict[tuple[str, str], PokemonRef | None] = {}
        self.volatile_sources: dict[tuple[PokemonRef, str], PokemonRef | None] = {}
        self.delayed_sources: dict[tuple[str, str], PokemonRef | None] = {}
        self.delayed_hit: tuple[PokemonRef, PokemonRef | None] | None = None
        self.weather_source: PokemonRef | None = None
        self.switched_in: PokemonRef | None = None
        self.fainted: set[PokemonRef] = set()
        self.move: BattleMove | None = None

    def parse(self, log: str) -> None:
        for line in log.splitlines():
            fields = line.split("|")
            if len(fields) < 2 or fields[0]:
                continue
            event, *args = fields[1:]
            if event in {"move", "turn", "upkeep", "win", "tie", "cant"}:
                self.finish_move()
                self.move = None
                self.delayed_hit = None
                self.switched_in = None
            if event == "move" and len(args) >= 2:
                self.handle_move(args)
                continue
            if not args:
                continue

            label = args[0]
            slot, _, nickname = label.partition(": ")
            side = slot[:2]
            target = self.resolve(label)
            source_label = next((arg[5:] for arg in args if arg.startswith("[of] ")), "")
            source = self.resolve(source_label)
            cause = effect_name(next(
                (arg[7:] for arg in args if arg.startswith("[from] ")), ""
            ))
            attacker = self.move.attacker if self.move else None

            if event in {"switch", "drag", "replace"} and len(args) >= 2:
                species = args[1].split(",", 1)[0]
                self.handle_switch(event, slot, nickname, species, target)
            elif event == "swap" and len(args) >= 2 and args[1].isdigit():
                destination = side + chr(ord("a") + int(args[1]))
                self.active[slot], self.active[destination] = (
                    self.active.get(destination, ("", None)), self.active.get(slot, ("", None))
                )
            elif event in {"-sidestart", "-sideend"} and len(args) >= 2:
                key = (side, effect_name(args[1]))
                if event == "-sidestart":
                    self.side_sources.setdefault(key, source or attacker)
                else:
                    self.side_sources.pop(key, None)
            elif event == "-swapsideconditions" and set(self.teams) == {"p1", "p2"}:
                self.side_sources = {
                    ("p2" if player == "p1" else "p1", effect): setter
                    for (player, effect), setter in self.side_sources.items()
                }
            elif event == "-weather" and "[upkeep]" not in args:
                self.weather_source = None if label == "none" else source or attacker
            elif event == "-cureteam":
                for ref in list(self.status_sources):
                    if ref[0] == side:
                        del self.status_sources[ref]
            elif target is None:
                continue
            elif event == "-status" and len(args) >= 2:
                self.handle_status(target, side, args[1], cause, source)
            elif event == "-curestatus":
                self.status_sources.pop(target, None)
            elif event in {"-start", "-end"} and len(args) >= 2:
                self.handle_effect(event, slot, target, effect_name(args[1]), source)
            elif event == "-heal" and len(args) >= 2 and args[1].split()[:1] != ["0"]:
                self.fainted.discard(target)
            elif event == "-damage" and len(args) >= 2:
                self.handle_damage(target, side, args[1], cause, source)
            elif event == "-activate" and len(args) >= 2 and effect_name(args[1]) == "Destiny Bond":
                if attacker is not None:
                    self.record_faint(attacker, target)
            elif event == "faint":
                self.record_faint(
                    target, None, self_ko=self.move is not None and self.move.name in SELF_KO_MOVES
                )

        self.finish_move()

    def handle_move(self, args: list[str]) -> None:
        attacker = self.resolve(args[0])
        target = self.resolve(args[2]) if len(args) >= 3 else None
        if attacker is None or (target is not None and target[0] == attacker[0]):
            target = None
        spread_targets = []
        for arg in args[3:]:
            if arg.startswith("[spread] "):
                spread_targets.extend(self.resolve(slot.strip()) for slot in arg[9:].split(","))
        first_hit = next(
            (ref for ref in spread_targets if ref and attacker and ref[0] != attacker[0]),
            None,
        )
        self.move = BattleMove(attacker, args[1], target, first_hit)

    def handle_switch(
        self, event: str, slot: str, nickname: str, species: str, target: PokemonRef | None
    ) -> None:
        side = slot[:2]
        if side not in self.teams:
            return
        if target is None or event == "replace":
            assigned = set(self.nicknames.values())
            roster = self.teams[side].pokemon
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
        previous = self.active.get(slot, ("", None))[1]
        if event != "replace" and previous is not None:
            for key in list(self.volatile_sources):
                if key[0] == previous:
                    del self.volatile_sources[key]
        self.active[slot] = (nickname, target)
        self.switched_in = target
        if target is not None:
            self.nicknames[side, nickname] = target

    def handle_status(
        self,
        target: PokemonRef,
        side: str,
        status: str,
        cause: str,
        source: PokemonRef | None,
    ) -> None:
        attacker = self.move.attacker if self.move else None
        if cause == "Toxic Spikes" or (
            not cause and status in {"psn", "tox"} and self.switched_in == target
            and (side, "Toxic Spikes") in self.side_sources
        ):
            source = self.side_sources.get((side, "Toxic Spikes"))
        else:
            if source is None and self.move and cause in {"", self.move.name}:
                source = attacker
        self.status_sources[target] = source

    def handle_effect(
        self,
        event: str,
        slot: str,
        target: PokemonRef,
        effect: str,
        source: PokemonRef | None,
    ) -> None:
        attacker = self.move.attacker if self.move else None
        if effect == "perish0":
            setter = self.volatile_sources.get((target, "perish3"))
            self.record_faint(target, setter, passive=True)
        elif effect in DELAYED_MOVES:
            if event == "-start" and self.move and self.move.target is not None:
                target_slot = next(
                    (position for position, (_, ref) in self.active.items() if ref == self.move.target),
                    None,
                )
                if target_slot is not None:
                    self.delayed_sources[target_slot, effect] = attacker
            elif event == "-end":
                self.delayed_hit = (target, self.delayed_sources.pop((slot, effect), None))
        elif event == "-start":
            self.volatile_sources[target, effect] = source or attacker
        else:
            self.volatile_sources.pop((target, effect), None)

    def handle_damage(
        self,
        target: PokemonRef,
        side: str,
        hp_condition: str,
        cause: str,
        source: PokemonRef | None,
    ) -> None:
        attacker = self.move.attacker if self.move else None
        if (
            not cause
            and self.move
            and attacker
            and target[0] != attacker[0]
            and self.move.first_hit is None
        ):
            self.move.first_hit = target
        is_delayed_hit = (
            self.delayed_hit is not None
            and self.delayed_hit[0] == target
            and cause in DELAYED_MOVES | {""}
        )
        if self.delayed_hit is not None and is_delayed_hit:
            source = self.delayed_hit[1]
            self.delayed_hit = None
        elif cause in {"brn", "psn", "tox"}:
            source = self.status_sources.get(target, source)
        elif cause in SIDE_DAMAGE:
            source = self.side_sources.get((side, cause), source)
        elif cause in {"Sandstorm", "Hail"}:
            source = self.weather_source or source
        elif cause:
            source = self.volatile_sources.get((target, cause), source)
        else:
            source = source or attacker
        hp, _, _ = hp_condition.partition(" ")
        if hp.split("/", 1)[0] != "0":
            return
        self.record_faint(
            target,
            source,
            self_ko=cause == "Recoil" or (
                not cause and self.move is not None and self.move.name in SELF_KO_MOVES
            ),
            passive=bool(cause) and not is_delayed_hit,
        )

    def resolve(self, label: str) -> PokemonRef | None:
        """Find a roster member by active slot or previously seen nickname."""
        slot, _, nickname = label.partition(": ")
        if slot in self.active and (not nickname or self.active[slot][0] == nickname):
            return self.active[slot][1]
        return self.nicknames.get((slot[:2], nickname))

    def credit_ko(self, victim: PokemonRef, source: PokemonRef | None) -> None:
        """Award a KO when the source belongs to an opposing team."""
        if source is not None and source[0] != victim[0]:
            self.teams[source[0]].pokemon_stats[source[1]].kos += 1

    def finish_move(self) -> None:
        """Award self-KO credit once the move's hit events have been read."""
        if self.credit_self_kos_to_no_one:
            return
        if self.move and self.move.self_fainted and self.move.attacker is not None:
            self.credit_ko(self.move.attacker, self.move.first_hit or self.move.target)

    def record_faint(
        self,
        victim: PokemonRef,
        source: PokemonRef | None,
        *,
        self_ko: bool = False,
        passive: bool = False,
    ) -> None:
        """Count a faint once and award or defer its associated KO credit."""
        if victim in self.fainted:
            return
        self.fainted.add(victim)
        self.teams[victim[0]].pokemon_stats[victim[1]].faints += 1
        if self_ko and self.move and self.move.attacker == victim:
            self.move.self_fainted = True
        elif not (passive and self.credit_passive_kos_to_no_one):
            self.credit_ko(victim, source)
