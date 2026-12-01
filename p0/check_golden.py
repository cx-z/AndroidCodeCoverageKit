"""Check real helper TSV against fixture markers; never substitutes for device execution."""
import argparse
import csv
from pathlib import Path


def check(report, fixture, selected, scope, suspended=False):
    """Aggregate all class/method contributors on each explicitly expected source line."""
    with report.open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    expected = {
        "javaA": "covered", "javaB": "uncovered", "javaPartial": "partial",
        "kotlinA": "covered", "kotlinB": "uncovered", "neverLoaded": "uncovered",
        "enabledA": "covered", "enabledB": "uncovered", "sameFileB": "uncovered",
        "inlineCall": "covered", "lambda": "covered",
        "inline": "covered", "externalA": "covered", "externalB": "uncovered",
        "property": "covered", "when": "partial", "safeElvis": "partial",
        "object": "covered", "companion": "covered", "interfaceDefault": "covered",
    }
    if selected == "ab":
        expected.update(javaB="covered", javaPartial="covered", kotlinB="covered",
                        enabledB="covered", sameFileB="covered", externalB="covered",
                        when="covered", safeElvis="covered", suspend="covered", resume="covered")
    elif suspended:
        expected.update(suspend="partial", resume="uncovered")
    for marker, state in expected.items():
        matches = []
        for source in fixture.glob("*/src/main/java/**/*"):
            if source.is_file():
                for line, text in enumerate(source.read_text().splitlines(), 1):
                    if text.strip().endswith("GOLD:" + marker):
                        matches.append((source, line))
        assert len(matches) == 1, (marker, matches)
        source, line = matches[0]
        # Package + SourceFile + line: basename alone would mix the two Shared files.
        contributors = [r for r in rows if r["source"] == source.name
                        and int(r["line"]) == line
                        and r["class"].rsplit("/", 1)[0] == str(source.parent).split("/java/")[1]]
        assert contributors, (marker, "missing measurement")
        covered = sum(int(r["covered"]) for r in contributors)
        missed = sum(int(r["missed"]) for r in contributors)
        actual = "partial" if covered and missed else "covered" if covered else "uncovered"
        assert state == actual, (marker, state, actual, contributors)
        print(marker, actual, covered, missed)
    if scope == "all":
        # This module locally disables coverage, but the selected product collects all modules.
        disabled = [r for r in rows if r["class"] == "coverage/disabled/Disabled"
                    and r["method"] == "value()I"]
        assert disabled and all(int(r["covered"]) > 0 and int(r["missed"]) == 0 for r in disabled)
        print("module-local-disabled value covered (all-module collection)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--paths", choices=["a", "ab"], default="a")
    parser.add_argument("--scope", choices=["all", "selective"], default="all")
    parser.add_argument("--suspended", action="store_true")
    args = parser.parse_args()
    check(args.report, Path(__file__).parent / "fixture", args.paths, args.scope, args.suspended)
