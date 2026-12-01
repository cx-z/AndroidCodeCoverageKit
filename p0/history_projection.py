"""P0 history proof, not wired into server publication or the MR exact-ref path."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
from ioscoverage.analysis.diff.git_diff_parser import GitFileStatus, parse_unified_zero_patch
from ioscoverage.analysis.mapping.source_region import build_file_line_mapping
from ioscoverage.analysis.mapping.mr_lines import verified_line_mapping


def mapping(old, new):
    """Use real Git hunks over frozen text, then apply existing ambiguity vetoes."""
    if old == new:
        pairs = {i: i for i in range(1, len(new.splitlines()) + 1)}
        return verified_line_mapping(old, new, pairs)
    with tempfile.TemporaryDirectory(prefix="p0-diff-") as temp:
        before, after = Path(temp) / "old", Path(temp) / "new"
        before.write_text(old)
        after.write_text(new)
        result = subprocess.run(["git", "diff", "--no-index", "--no-ext-diff", "--no-textconv", "--unified=0",
                                 str(before), str(after)], capture_output=True, text=True, timeout=20)
        if result.returncode != 1:
            raise ValueError("Git diff failed")
        diff = parse_unified_zero_patch(result.stdout, [GitFileStatus("M", "History.java", "History.java", None)])[0]
        pairs = build_file_line_mapping("History.java", old, new, diff).current_to_historical_lines
        return verified_line_mapping(old, new, pairs)


def complete_lines(rows, class_name):
    """Historical partial cannot become a complete-line candidate."""
    sums = {}
    for row in rows:
        if row["class"] == class_name:
            hit, miss = sums.setdefault(int(row["line"]), [0, 0])
            sums[int(row["line"])] = [hit + int(row["covered"]), miss + int(row["missed"])]
    return {line for line, (hit, miss) in sums.items() if hit > 0 and miss == 0}


def project(old, new, historical_complete, current_complete=()):
    """Always merge history, including an identical-source current Build with zero hits."""
    pairs, ambiguous = mapping(old, new)
    return {line: "covered" if line in current_complete or pairs.get(line) in historical_complete
            else "unknown" if line in ambiguous else "uncovered"
            for line in range(1, len(new.splitlines()) + 1)}


def formal_proof(old_source, new_source, old_method, new_method, current_line):
    """Prove pure static int methods or entry-prefix fragments; reject other structures.

    The fragment proof requires no branches, handlers, calls, heap accesses or
    throwing arithmetic anywhere in the method; exact entry-to-fragment operands,
    unchanged source identity, and an empty operand stack at the boundary (store or
    return). Thus no changed predecessor, hidden dependency or alternate entry is
    erased by merely hashing opcodes. Broader JVM/Kotlin proof remains a P0 gate.
    """
    if old_method["owner"] != new_method["owner"] or old_method["identity"] != new_method["identity"]:
        return None
    if old_method["access"] != new_method["access"] or not new_method["access"] & 8:
        return None
    if old_method["exceptions"] != "[]" or new_method["exceptions"] != "[]":
        return None
    allowed = {2, 3, 4, 5, 6, 7, 8, 16, 17, 21, 54, 96, 100, 104, 172, 177}
    old, new = old_method["instructions"], new_method["instructions"]
    if not old or not new or any(int(i["operation"].split(":")[0]) not in allowed for i in old + new):
        return None
    pairs, _ = mapping(old_source, new_source)
    if current_line not in pairs:
        return None
    if [i["operation"] for i in old] == [i["operation"] for i in new]:
        if all(pairs.get(b["line"]) == a["line"] for a, b in zip(old, new)):
            return "pure_static_method"
    old_end = max((i["index"] for i in old if i["line"] == pairs[current_line]), default=-1)
    new_end = max((i["index"] for i in new if i["line"] == current_line), default=-1)
    if old_end < 0 or old_end != new_end:
        return None
    left, right = old[:old_end + 1], new[:new_end + 1]
    if int(right[-1]["operation"].split(":")[0]) not in {54, 172, 177}:
        return None
    if [i["operation"] for i in left] != [i["operation"] for i in right]:
        return None
    if not all(pairs.get(b["line"]) == a["line"] for a, b in zip(left, right)):
        return None
    return "pure_entry_prefix"
