"""Base adapter protocol (Section 7.3).

Adapters are responsible for: name translation, unit conversion,
stock/flow interpretation, temporal alignment, proxy declaration,
provenance annotation, and state-dependent disaggregation.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class AdapterError(Exception):
    """Base error for adapter failures."""


class MissingOntologyEntityError(AdapterError):
    """Required ontology entity is absent."""


class IncompatibleUnitsError(AdapterError):
    """Units are incompatible between source and target."""


class UndocumentedStaticCoefficientError(AdapterError):
    """A mapping requiring weight_fn uses undocumented static coefficients."""


class TemporalFrequencyMismatchError(AdapterError):
    """Temporal frequency mismatch exceeds tolerance."""


@dataclass(frozen=True)
class VariableMapping:
    """Maps a source variable to one or more ontology targets (Section 7.2)."""

    source_var: str
    target_vars: list[str]
    weight_fn: Callable[[dict[str, Any], float], list[float]]
    equation_source: str
    notes: str = ""
    is_static: bool = False

    def get_weights(
        self, state: dict[str, Any], t: float
    ) -> list[float]:
        """Compute mapping weights. Must sum to 1.0."""
        weights = self.weight_fn(state, t)
        total = sum(weights)
        if abs(total - 1.0) > 1e-9:
            raise ValueError(
                f"Weights for {self.source_var} sum to {total}, not 1.0"
            )
        return weights


@runtime_checkable
class BaseAdapter(Protocol):
    """Protocol for all adapters."""

    name: str
    version: str

    def translate_name(self, source_name: str) -> str:
        """Translate a source variable name to an ontology name."""

    def convert_units(
        self, value: float, source_unit: str, target_unit: str
    ) -> float:
        """Convert a value between source and target units."""

    def get_mappings(self) -> list[VariableMapping]:
        """Return variable mappings declared by this adapter."""

    def validate(self) -> list[str]:
        """Return a list of validation issue messages."""
