# Solving techniques and deduction rules

Nodoku implements 73 named techniques through 48 detectors, following
[HoDoKu](https://hodoku.sourceforge.net/en/techniques.php) terminology and
deduction rules. Detectors run in difficulty order and return the first
applicable move they find within their search limits. Levels are **easy**,
**medium**, **hard** and **expert**; the last combines HoDoKu's unfair and
extreme tiers. Unsupported variants are listed below.

The following deductions use candidate constraints, counting arguments and
proof by cases. A strong link means at least one endpoint is true (for a
single digit in a house with exactly two candidate positions, exactly one
is true). A weak link means both endpoints cannot be true simultaneously,
for example different candidates in one cell or the same digit in peer cells.

## The full list

| Level | Techniques |
|---|---|
| Easy | Full House, Naked Single, Hidden Single |
| Medium | Locked Pair, Locked Triple, Locked Candidates (Pointing, Claiming), Naked Pair, Hidden Pair, Naked Triple, Hidden Triple |
| Hard | X-Wing, Skyscraper, 2-String Kite, Turbot Fish, Empty Rectangle, Remote Pair, Naked Quadruple, Hidden Quadruple, Unique Rectangle (Types 1-6), Hidden Rectangle, Avoidable Rectangle (Types 1-2), BUG+1, Swordfish, XY-Wing, XYZ-Wing, W-Wing, Simple Coloring (Color Trap, Color Wrap), Multi-Colors (Types 1-2) |
| Expert | Finned and Sashimi X-Wing / Swordfish / Jellyfish, WXYZ-Wing, Jellyfish, Sue de Coq, X-Chain, XY-Chain, AIC, Grouped AIC, Nice Loop and Grouped Nice Loop (Discontinuous, Continuous), ALS-XZ, ALS-XY-Wing, ALS Chain, Death Blossom, Franken and Mutant X-Wing / Swordfish (plain and finned) |
| Expert, last resort | Kraken Fish, Forcing Chain and Forcing Net (Contradiction, Verity), Template Set, Template Delete |

**Last resort.** These detectors use exhaustive candidate layouts or
conditional implications rather than local patterns. A move follows from a
proved contradiction or a necessary consequence, not an accepted guess.
They run after pattern detectors and are excluded from generation, bank
construction and drills. Expert puzzles therefore target pattern techniques.

## Singles and subsets

**Full House.** A house with one empty cell gets the one missing digit. (The
simplest single; it is checked before Naked Single so the hint names it.)

**Naked Quadruple.** Four cells of a house whose candidates use only four digits
between them. Four cells need four different digits, and only four are on offer,
so those four digits are used up there (pigeonhole principle). The rest of the house
cannot hold them.

**Hidden Quadruple.** Four digits that fit only in the same four cells of a house.
Each digit must go somewhere in the house, so the four cells are taken by those
four digits, and every other candidate leaves them.

## Single-digit patterns

Skyscraper, 2-String Kite and Turbot Fish are all two strong links
joined by a weak link: one end or the other must be d.

**Empty Rectangle.** In a box, d's spots all lie on one row R and one column C of
the box (not all on one line, which would be Locked Candidates). Outside the box,
a column holds d in exactly two cells: one in row R, the other in row R2. Target:
row R2, column C.
- If the row-R end of the link is d, the box's d cannot be in row R, so it is in
  column C inside the box. The target is in column C: not d.
- If it is not, the other end (row R2) is d. The target is in row R2: not d.

The same works turned 90 degrees (a row link, target in row R).

## Fish

A basic fish (X-Wing, Swordfish, Jellyfish) has n **base** lines where d fits only
inside n **cover** lines. Each base line needs its d, and they must sit in
different cover lines, so the cover lines' d's are all used up by the base lines.

**Finned fish.** Some base candidates (the **fins**) fall outside the cover lines,
but all the fins sit in one box. Target: a d in a cover line, outside the base
lines, inside the fins' box.
- If no fin is d, the fish holds, and the target (in a cover line) is not d.
- If a fin is d, the target shares its box, so it is not d.

**Sashimi fish.** A finned fish where some base line keeps only one candidate once
the fins are set aside, so without the fins there would be no fish at all. The
same two cases prove it.

## Wings

**WXYZ-Wing.** Four cells (a hinge and three cells it sees) hold only four digits
between them. A digit is **restricted** if all the cells holding it see each
other, so it can appear at most once among the four. If every digit but one, z,
is restricted:
- Suppose none of the four is z. Then all four take values from three restricted
  digits, each usable once: only three values for four cells. Impossible.
- So some z-cell is z, and z leaves every cell that sees all the z-cells.

## Uniqueness

These add one premise: **the puzzle has exactly one solution.** Nodoku checks that
before teaching on any puzzle, so the premise holds. The generator does NOT use
these techniques when it digs, because there it is proving uniqueness, and using
them would be circular.

**The deadly pattern.** Four empty cells in two rows, two columns and two boxes,
all ending up as a/b, could swap their a's and b's: every row, column and box
would still be valid. Two solutions. So that cannot happen.

**Unique Rectangle.** Four such cells all still hold a and b. "Floor" corners are
exactly a/b; "roof" corners have extra digits. Since the four cannot all become
a/b, some roof corner takes an extra digit:
- **Type 1:** one roof corner. It must take an extra, so it cannot be a or b.
- **Type 2:** two roof corners in one house, both a/b plus the same digit x. One of
  them is x, so x leaves cells that see both.
- **Type 3:** the roof corners together act like one cell holding their extra
  digits. With k more cells of their house it can form a naked set of k+1 digits,
  which then leave the rest of the house.
- **Type 4:** in a house the two roof corners share, a fits only in the roof. So
  one roof corner is a, and if the other were b the rectangle could swap: b leaves
  both.
- **Type 5:** like Type 2, but the roof corners (two diagonal, or three) do not
  share a house. One of them is x, so x leaves cells that see all of them.
- **Type 6:** roof corners on a diagonal, and a fits only in the rectangle along
  both rows (or both columns). If a roof corner were a, the other corners would be
  forced into a swappable pattern, so a leaves both roof corners.

**Hidden Rectangle.** One corner is exactly a/b. At the opposite corner X, a fits
only in the rectangle along X's row and X's column. If X were b, a would be forced
into the two corners next to X, the a/b corner into b, and the rectangle could
swap. So X is not b.

**BUG+1.** Every empty cell has two candidates except one cell with three, and
every candidate appears exactly twice in every house, except that one digit d
appears three times in that cell's houses. If the cell were not d, the grid would
be a **BUG** (bivalue universal grave): every cell two candidates, every digit
twice per house. A BUG never has exactly one solution. So the cell is d.

## Locked subsets and coloring

**Locked Pair / Triple.** N cells where a box meets a row or column hold only N
digits. They're a naked set in both houses at once, so the N digits leave the rest
of the line and the rest of the box.

**Remote Pair.** A chain of cells that all hold only {a, b}, each seeing the next.
Neighbors must differ, so the cells alternate a, b, a, b. Two cells an odd number
of steps apart hold different digits: one is a and the other b. A cell that sees
both can be neither.

**Multi-Colors.** Color each cluster of d's strong links in two colors; in each
cluster exactly one color is d.
- **Type 1:** color A1 of cluster A sees color B1 of cluster B, so they cannot both
  be d. So A2 or B2 is d, and d leaves cells that see both A2 and B2.
- **Type 2:** color A1 sees both colors of cluster B. One of B's colors is d, so A1
  cannot be, anywhere.

**Avoidable Rectangle.** Like a Unique Rectangle, but some corners are already
solved, none of them givens. If the four ended up a/b/b/a, the solved ones could
swap with the open ones and the puzzle would have two solutions.
- **Type 1:** three corners solved as a, b, b; the fourth cannot be a.
- **Type 2:** two corners in a line solved a and b; the other two hold {b, x} and
  {a, x}. They cannot be b and a, so one is x, and x leaves cells that see both.

The board retains the original givens to distinguish them from later
placements. A drill treats all initially filled cells as givens, so the
drill builder excludes Avoidable Rectangle.

**Sue de Coq.** Two or three cells C where a box meets a line hold digits V (at
least two more digits than cells). Pick helper cells D in the line outside the
box and E in the box outside the line, all holding only digits from V, with no
digit in both D and E, so that C, D and E together have exactly as many cells as V
has digits. Then they hold each digit of V exactly once. A digit E does not hold
must be in C or D, so it leaves the rest of the line; a digit D does not hold
leaves the rest of the box.

## Chains

A chain alternates **strong** links ("if A is false, B is true") and **weak**
links ("if A is true, B is false"). Nodes are candidates (d in a cell), or for
grouped chains, d in two or three cells of one box that all sit on one line.

**AIC (and its named cases).** A chain that starts and ends with a strong link
proves "the start is true or the end is true." Any candidate that weakly links to
both ends is false. If every node is the same digit it is an **X-Chain**; if every
cell holds two candidates and each strong link is inside a cell, it is an
**XY-Chain**. Turbot Fish and XY-Wing are the shortest cases.

**Nice Loop.** A chain that returns to where it started.
- **Discontinuous:** the chain leaves its start by a strong link and comes back by
  one. If the start were false, the chain would force it true, so it is true.
  (HoDoKu also calls the "start is false" case a discontinuous loop; Nodoku names
  that one an AIC, because the elimination and the proof are the same.)
- **Continuous:** the links alternate all the way round and the last node weakly
  links back to the first. Then every weak link is strong too: a digit on a weak
  link leaves other cells that see both of its nodes, and a cell where the loop
  switches digits keeps only those two.

**Search strategy.** Breadth-first search over (candidate, parity) from
each start, bounded to 14 links. Retain the shortest chain found that
supports a deduction. This favors shorter explanations and bounds search.

## Almost Locked Sets

An **ALS** is N cells in one house holding N + 1 digits: take one digit away and
it is locked. Two ALSs share a **restricted common** digit x when every x in one
sees every x in the other, so at most one of them holds x.

**ALS-XZ.** A and B share a restricted x. One of them does not hold x, so it is
locked without it, and then every other digit z they share sits in A or in B. A
z outside them that sees every z in both is false. With two restricted digits
(doubly linked), both are locked and more eliminations follow.

**ALS-XY-Wing.** Three ALSs: A and C each share a restricted digit with B (x and
y). B cannot lose both, so A or C is locked, and a digit z they share leaves cells
that see every z in both.

**ALS Chain.** The same idea with three to five ALSs in a row, each joined to the
next by a restricted digit different from the one before. If the first is not
locked it holds x1, so the second does not, so the second is locked and holds x2,
and so on: the first or the last is locked.

**Death Blossom.** A stem cell with 2 to 4 candidates. Each candidate d has its
own petal: an ALS where every d sees the stem. Whatever the stem holds, that
petal loses d and is locked, so it holds every other digit it has. A digit z
that every petal holds (and the stem does not) lands in that petal, so z leaves
cells that see every z in every petal.

## Complex fish

A fish on d takes N **base** houses whose d's do not overlap and N **cover** houses
that contain every base d. Each base needs its d, inside the covers, and the
covers can hold d only N times, so d leaves the covers' other cells.

- **Franken fish:** boxes on one side (rows and boxes against columns and boxes).
- **Mutant fish:** rows and columns mixed on the same side.
- **Fins:** base d's outside the covers. Either a fin is d or the fish holds, so
  only cover cells that see every fin lose d.

Nodoku stores houses as 81-bit masks, so "covers every base cell" is a bitwise
AND. Sizes 2 and 3 only; Franken and Mutant Jellyfish are rare and slow.

## Last resort

**Template Set / Delete.** A digit's final layout uses each row, column and box
exactly once: 46,656 possible layouts, enumerated once and cached. Keep the ones
that fit the current candidates. A cell every surviving layout uses gets the
digit; a candidate no layout uses goes.

**Kraken Fish.** A finned fish (any family) and a cover cell that does not see every
fin. Either the fish holds, and the cover cell loses d, or some fin is d. If
assuming each fin is d forces the cell to lose d through a forcing chain, it
loses d either way.

**Forcing Chain / Net.** Assume a candidate is true and follow what it forces.
A **chain** follows one implication at a time; a **net** also applies singles
after every step, so an implication can need several earlier ones.
- **Contradiction:** if the assumption forces some candidate both true and false
  (a net also catches a cell with no candidate left, two digits in one cell, or a
  house with no place left for a digit), it was false.
- **Verity:** if every candidate of a cell (or every spot of d in a house) forces
  the same fact, that fact is true.

## Not included, and why

- **Fish of size 4 and up in the complex families** (Franken and Mutant Jellyfish,
  and HoDoKu's size 5-7 Squirmbag, Whale and Leviathan): the search grows fast and
  they almost never fire once everything else has been tried. Siamese fish are
  two finned fish reported together, which Nodoku reports one at a time.
- **ALSs bigger than four cells, ALS chains longer than five, Sue de Coq
  extensions:** same reason.
- **Brute Force:** excluded from the teaching detector set. Solution search
  used for puzzle validation is separate from the logical hint pipeline.

In the recorded benchmark, the full detector set solved all 117 hard puzzles
that the 27-detector set could not finish. This demonstrates coverage on
that workload, not completeness across all Sudoku puzzles.

## Correctness checks

- `check_soundness.py` walks real solves and, at **every** position, runs **every**
  detector (not just the one the solver picks), checking each move against the
  known solution: a placement must be the answer, an elimination must never remove
  it: the invariant "the true digit is never eliminated", checked against the known solution. `python -m scripts.check_soundness 1000 2026 2`: 1,510,322 detector
  moves on 1,000 minimal puzzles, 0 wrong.
- `test_advanced.py` builds each pattern by hand on an open grid and checks the exact
  move, plus the cases that must not fire (a rectangle inside one box, a box whose
  spots are all on one line, a fin outside a cover box).
- Every stored drill asks for exactly its technique, and its template explanation
  passes the guard at both levels and in both modes.
- `test_hodoku.py` replays a real position for 32 of the 35 chain, ALS, complex
  fish, pattern and last-resort names, each captured by running every such detector at every position of 19 hard puzzles and
  checked against the solution. It reruns the detector and checks the exact move
  and its explanation. The other three (Mutant Swordfish, Forcing Net (Verity),
  Avoidable Rectangle (Type 2)) never fired first in those puzzles;
  `check_soundness.py` still runs their detectors at every position.
- On the 117 "stuck" puzzles, every step of every solve (34,384 explanations at both
  levels and in both modes) passed the guard with 0 false rejects.
