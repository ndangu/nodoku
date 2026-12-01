"""Shared deduction contract for the solver and explanation layer.

- Step: verified description of one logical move.
- The solver makes Steps -> the LLM layer only rewords them and is checked
  against them.
- Tiers: basic, intermediate, advanced, expert (technique difficulty);
  puzzles.py maps each one to a puzzle level.
- cell_name: cell index -> "r3c5" (the form the LLM and UI see).

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from dataclasses import dataclass, field


# ----------------------------------------------------------------------
# DIFFICULTY TIERS
# ----------------------------------------------------------------------

# tiers follow HoDoKu's grouping, easiest first
TIER_BASIC = "basic"                # singles
TIER_INTERMEDIATE = "intermediate"  # locked candidates, pairs, triples
TIER_ADVANCED = "advanced"          # fish, wings, uniqueness
TIER_EXPERT = "expert"              # finned and sashimi fish, WXYZ-Wing


# ----------------------------------------------------------------------
# SHARED TYPE ALIASES
# ----------------------------------------------------------------------

Cell = int                     # 0-80, row-major: row = cell // 9
Digit = int                    # 1-9
Candidate = tuple[Cell, Digit]  # a digit that may go in a cell
House = list[Cell]             # a row, column or box: 9 cells


# ----------------------------------------------------------------------
# HUMAN-READABLE IDENTIFIERS
# ----------------------------------------------------------------------

def cell_name(cell: Cell) -> str:
    """Convert a cell index to its Sudoku coordinate.

    Returns:
        the 1-based name, like "r3c5".
    """
    return f"r{cell // 9 + 1}c{cell % 9 + 1}"


# ----------------------------------------------------------------------
# SOLVING STEP DATA CONTRACT
# ----------------------------------------------------------------------

@dataclass
class Step:
    """One logical move found by the solver.

    A step either places digits or removes candidates. `highlight_cells`
    holds the cells the technique reasoned about, so the UI can show the
    pattern and the explanation can point at it. `reason` is a plain
    sentence written by the solver itself, true without any LLM.

    Attributes:
        technique: the HoDoKu name, from the controlled vocabulary.
        tier: one of the TIER_* constants.
        reason: the solver's own explanation.
        placements: digits to place; empty for eliminations.
        eliminations: candidates to remove; empty for placements.
        highlight_cells: cells the pattern lives in.
        highlight_house: the house the pattern lives in, like "row 3";
            empty when the pattern spans several houses.
    """

    technique: str
    tier: str
    reason: str
    placements: list[Candidate] = field(default_factory=list)
    eliminations: list[Candidate] = field(default_factory=list)
    highlight_cells: list[Cell] = field(default_factory=list)
    highlight_house: str = ""

    def to_dict(self) -> dict:
        """Convert the step to the JSON form the LLM layer is checked against.

        Returns:
            a dict of plain values, safe for `json.dumps`.
        """
        return {
            "technique": self.technique,
            "tier": self.tier,
            "reason": self.reason,
            "placements": [{"cell": c, "digit": d}
                           for c, d in self.placements],
            "eliminations": [{"cell": c, "digit": d}
                             for c, d in self.eliminations],
            "highlight_cells": list(self.highlight_cells),
            "highlight_house": self.highlight_house,
        }

    def summary(self) -> str:
        """Describe the step on one line, for the console solve path."""
        if self.placements:
            moves = ", ".join(f"{cell_name(c)}={d}"
                              for c, d in self.placements)
            action = f"place {moves}"
        else:
            moves = ", ".join(f"{cell_name(c)}≠{d}"
                              for c, d in self.eliminations)
            action = f"eliminate {moves}"
        return f"[{self.tier}] {self.technique}: {action}"
