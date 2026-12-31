"""Base sector protocol and run context.

Defines the contract that all sectors must satisfy (Section 5.1)
and the RunContext passed through the engine.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from pyworldx.core.quantities import Quantity

# ── Provider capabilities ─────────────────────────────────────────────
#
# Sectors switch production equations on installed *providers*, never on
# the mere presence or value of a shared-state key.  The engine derives
# these capabilities from sector.declares_writes(); unit tests can pass
# them directly to RunContext(capabilities=...) without building an Engine.

CAPABILITY_ENERGY_SUPPLY = "energy_supply"
CAPABILITY_HUMAN_CAPITAL = "human_capital"
CAPABILITY_PHOSPHORUS = "phosphorus"

CAPABILITY_WRITER_KEYS: dict[str, frozenset[str]] = {
    CAPABILITY_ENERGY_SUPPLY: frozenset(
        {"fossil_output", "sustainable_output", "technology_output"}
    ),
    CAPABILITY_HUMAN_CAPITAL: frozenset({"human_capital_multiplier"}),
    CAPABILITY_PHOSPHORUS: frozenset({"phosphorus_availability"}),
}


def detect_capabilities(sectors: Iterable[object]) -> frozenset[str]:
    """Return capabilities provided by the installed sector instances.

    Detection is based on each sector's declared writes.  The
    CentralRegistrar and other infrastructure are not supply providers:
    only sectors that write the relevant physical output/capability keys
    count as providers.
    """
    capabilities: set[str] = set()
    for sector in sectors:
        declares_writes = getattr(sector, "declares_writes", None)
        if not callable(declares_writes):
            continue
        writes = set(declares_writes())
        for capability, writer_keys in CAPABILITY_WRITER_KEYS.items():
            if writes & writer_keys:
                capabilities.add(capability)
    return frozenset(capabilities)


@dataclass
class RunContext:
    """Shared context passed to sectors during each compute call.

    Carries configuration, master timestep, inter-sector communication
    values (frozen last-known for multi-rate boundaries), and the
    engine-detected provider capabilities.
    """

    master_dt: float = 1.0
    t_start: float = 0.0
    t_end: float = 200.0
    shared_state: dict[str, Quantity] = field(default_factory=dict)
    capabilities: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        # Accept any iterable/set passed by callers and keep the canonical
        # immutable form for deterministic membership checks.
        if not isinstance(self.capabilities, frozenset):
            self.capabilities = frozenset(self.capabilities)

    def has_capability(self, capability: str) -> bool:
        """Return True when a provider for ``capability`` is installed."""
        return capability in self.capabilities

    def get_input(self, name: str) -> Quantity:
        """Retrieve a named value from the shared inter-sector state."""
        if name not in self.shared_state:
            raise KeyError(
                f"Required input '{name}' not found in shared state. "
                f"Available: {list(self.shared_state.keys())}"
            )
        return self.shared_state[name]


def ctx_has_capability(ctx: object, capability: str) -> bool:
    """Capability query that also tolerates minimal test-double contexts."""
    checker = getattr(ctx, "has_capability", None)
    if callable(checker):
        return bool(checker(capability))
    return capability in getattr(ctx, "capabilities", ())


@runtime_checkable
class BaseSector(Protocol):
    """Protocol defining the sector contract (Section 5.1).

    Every sector must implement this interface.
    """

    name: str
    version: str
    timestep_hint: float | None

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        """Return initial stock values with units."""

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        """Compute flows, auxiliaries, and observables for this timestep.

        Returns a dict of named Quantity outputs including derivatives
        of stocks (prefixed with 'd_' by convention) and auxiliary values.
        """

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        """Declare intra-sector algebraic loop expectations."""

    def metadata(self) -> dict[str, object]:
        """Return sector metadata per Section 5.4."""

    def declares_reads(self) -> list[str]:
        """Names of variables this sector reads from other sectors."""

    def declares_writes(self) -> list[str]:
        """Names of variables this sector writes to shared state."""
