"""Apply the easiest available logical deduction until solved or stuck.

1. find_next_step: first detector in TECHNIQUES order that fires.
2. apply_step: place its digits, remove its candidates.
3. Repeat until solved or stuck.

- Never guesses: stuck -> stops and says so.
- Board invalid after a step -> raises (a detector bug).
- hardest_tier: hardest tier a solve needed.
"""

from nodoku.board import Board
from nodoku.techniques import TECHNIQUES


# ----------------------------------------------------------------------
# DETECTOR SELECTION AND APPLICATION
# ----------------------------------------------------------------------


def find_next_step(board, techniques=None):
    """Return the easiest move that applies, or None if logic is stuck.

    Args:
        board: the board to search.
        techniques: detectors to try, easiest first; defaults to all of
            them (benchmarks pass a smaller set to compare).
    """
    for technique in (techniques or TECHNIQUES):
        step = technique(board)
        if step:
            return step
    return None


def apply_step(board, step):
    """Apply a step's placements and eliminations to the board in place."""
    for cell, digit in step.placements:
        board.place(cell, digit)
    for cell, digit in step.eliminations:
        board.eliminate(cell, digit)


# ----------------------------------------------------------------------
# LOGICAL SOLVE AND DIFFICULTY
# ----------------------------------------------------------------------


def solve(board, record=False, techniques=None):
    """Apply ordered logical deductions until solved or no technique applies.

    Returns:
        (solved, steps): whether the board is solved, and every step taken.

    Raises:
        RuntimeError: If a deduction leaves the board invalid (a detector bug).
    """
    steps = []
    while not board.is_solved():
        step = find_next_step(board, techniques)
        if step is None:
            break
        steps.append(step)
        apply_step(board, step)
        # every deduction must preserve board validity
        if not board.is_valid():
            raise RuntimeError(f"Invalid board after {step.technique}")
    return board.is_solved(), steps


def hardest_tier(steps):
    """Return the maximum difficulty tier used in the solve path."""
    order = {"basic": 0, "intermediate": 1, "advanced": 2, "expert": 3}
    return max((s.tier for s in steps), key=lambda t: order[t],
               default="basic")


if __name__ == "__main__":
    import sys

    wiki = ("530070000600195000098000060800060003"
            "400803001700020006060000280000419005000080079")
    puzzle = sys.argv[1] if len(sys.argv) > 1 else wiki
    board = Board.from_string(puzzle)
    print("Puzzle:\n" + str(board) + "\n")
    solved, steps = solve(board, record=True)
    for i, s in enumerate(steps, 1):
        print(f"{i:3}. {s.summary()}")
    print()
    print("Solved!" if solved else "Stuck: no technique applies.")
    print(f"Hardest technique tier used: {hardest_tier(steps)}")
    print("\nResult:\n" + str(board))
