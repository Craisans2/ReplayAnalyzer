"""Data shared by the replay analyzer and its battle tracker."""

from dataclasses import dataclass, field


@dataclass
class PokemonStats:
    kos: int = 0
    faints: int = 0


@dataclass
class Team:
    """A player’s roster and the battle stats for each Pokémon."""

    player_name: str
    pokemon: list[str] = field(default_factory=list)
    pokemon_stats: list[PokemonStats] = field(init=False)

    def __post_init__(self) -> None:
        """Create a set of counters for each Pokémon in roster order."""
        self.pokemon_stats = [PokemonStats() for _ in self.pokemon]
