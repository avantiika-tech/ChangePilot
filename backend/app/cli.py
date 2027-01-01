"""Command-line interface for ChangePilot.

Usage:
    changepilot analyze OLD_SPEC NEW_SPEC [PROJECT] [--json] [--fail-on ...]
    changepilot review-patch ORIGINAL PROPOSED [--json]

Exit codes:
    0  no problems at the selected --fail-on level / patch ready for review
    1  problems found (breaking changes, affected calls) / patch blocked
    2  invalid input (missing file, unreadable spec, bad arguments)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

import yaml

from app import __version__
from app.migration_pipeline import analyze_migration, review_migration_patch


EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_INPUT_ERROR = 2

FAIL_ON_CHOICES = ("breaking", "affected", "never")


class InputError(Exception):
    """Raised for user input problems that should exit with code 2."""


def _require_file(path: Path, label: str) -> None:
    if not path.is_file():
        raise InputError(f"{label} not found: {path}")


def _display_path(file_path: str | None, project: Path) -> str:
    if not file_path:
        return "<unknown>"
    try:
        return Path(file_path).resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return Path(file_path).as_posix()


def _format_step(
    number: int,
    step: dict[str, Any],
    project: Path,
) -> list[str]:
    """Describe one API change in full."""
    tag = "BREAKING" if step["breaking"] else "non-breaking"
    lines = [
        f"{number}. [{tag}] {step['method']} {step['path']} "
        f"- {step['change_type']}",
        f"   {step['summary']}",
    ]

    if step["affected_calls"]:
        lines.append("   Affected code:")
        for call in step["affected_calls"]:
            location = _display_path(call.get("file"), project)
            note = (
                "  [different host - is this the same API?]"
                if call.get("different_host")
                else ""
            )
            if call.get("handled"):
                note += f"  [{call['handled']}]"
            lines.append(
                f"     - {location}:{call.get('line')}  "
                f"{call.get('call', '')}({call.get('url') or '<dynamic url>'})"
                f"{note}"
            )
    else:
        lines.append("   Affected code: none found")

    lines.append(f"   Action: {step['patch_action']}")
    lines.append(f"   {step['recommendation']}")
    lines.append("")
    return lines


def _format_analysis(
    report: dict[str, Any],
    project: Path,
    show_all: bool = False,
) -> str:
    summary = report["summary"]
    plan = report["migration_plan"]

    lines = [
        "ChangePilot API migration report",
        "",
        f"  API changes:        {summary['total_changes']}",
        f"  Breaking changes:   {summary['breaking_changes']}",
        f"  Affected calls:     {summary['affected_call_sites']} "
        f"({summary['breaking_call_sites']} by breaking changes)",
        "",
    ]

    not_checked = report["not_checked"]
    if not_checked:
        lines.append("NOT CHECKED - review these yourself:")
        lines.extend(f"  - {warning}" for warning in not_checked)
        lines.append("")

    if not plan:
        lines.append(
            "No API changes detected in the parts that were checked."
            if not_checked
            else "No API changes detected between the two specs."
        )
        return "\n".join(lines)

    # Show breaking changes and anything touching code first.
    ordered = sorted(
        plan,
        key=lambda step: (
            not step["breaking"],
            step["open_call_count"] == 0,
            step["affected_call_count"] == 0,
        ),
    )

    detailed = [
        step
        for step in ordered
        if show_all or (step["breaking"] and step["open_call_count"])
    ]
    for number, step in enumerate(detailed, start=1):
        lines.extend(_format_step(number, step, project))

    if not show_all:
        handled = [
            (step, call)
            for step in ordered
            if step["breaking"] and not step["open_call_count"]
            for call in step["affected_calls"]
        ]
        if not detailed:
            kind = "other breaking" if handled else "breaking"
            lines.append(f"No {kind} changes found in the calls in your code.")
            lines.append("")
        if handled:
            lines.append("Looks already handled (please confirm):")
            lines.extend(
                f"  - {_display_path(call.get('file'), project)}:"
                f"{call.get('line')} {call['handled']}. "
                f"{step['method']} {step['path']}: {step['summary']}"
                for step, call in handled
            )
            lines.append("")

        others = [
            step
            for step in ordered
            if step["breaking"] and not step["affected_calls"]
        ]
        if others:
            lines.append("Other breaking changes (no matching call found):")
            lines.extend(
                f"  - {step['method']} {step['path']}: {step['summary']}"
                for step in others
            )
            lines.append("")

        quiet = [step for step in ordered if not step["breaking"]]
        if quiet:
            touching = sum(1 for step in quiet if step["affected_calls"])
            lines.append(
                f"{len(quiet)} non-breaking change(s) not shown, {touching} on "
                "endpoints your code calls. Use --all to see everything."
            )
            lines.append("")

    lines.append(
        "ChangePilot never edits your code. Review each recommendation "
        "before changing anything."
    )
    return "\n".join(lines)


def _should_fail(report: dict[str, Any], fail_on: str) -> bool:
    summary = report["summary"]
    if fail_on == "breaking":
        return summary["breaking_changes"] > 0
    if fail_on == "affected":
        return any(
            step["breaking"] and step["open_call_count"] > 0
            for step in report["migration_plan"]
        )
    return False


def _run_analyze(args: argparse.Namespace) -> int:
    old_spec = Path(args.old_spec)
    new_spec = Path(args.new_spec)
    project = Path(args.project)

    _require_file(old_spec, "Old spec")
    _require_file(new_spec, "New spec")
    if not project.is_dir():
        raise InputError(f"Project directory not found: {project}")

    try:
        report = analyze_migration(
            old_spec_path=old_spec,
            new_spec_path=new_spec,
            project_path=project,
        )
    except yaml.YAMLError as error:
        raise InputError(f"Could not parse spec as YAML/JSON: {error}") from error
    except ValueError as error:
        raise InputError(str(error)) from error

    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(_format_analysis(report, project, args.all))

    return EXIT_FINDINGS if _should_fail(report, args.fail_on) else EXIT_OK


def _run_review_patch(args: argparse.Namespace) -> int:
    original = Path(args.original)
    proposed = Path(args.proposed)

    _require_file(original, "Original file")
    _require_file(proposed, "Proposed file")

    try:
        original_code = original.read_text(encoding="utf-8")
        proposed_code = proposed.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"Could not read file: {error}") from error

    filename = args.filename or original.name
    result = review_migration_patch(
        original_code=original_code,
        proposed_code=proposed_code,
        filename=filename,
    )

    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        status = "READY FOR REVIEW" if result["ready_for_review"] else "BLOCKED"
        print(f"Patch status: {status}")
        for error in result["policy"].get("errors", []):
            print(f"  - {error}")
        patch_text = result["preview"].get("patch")
        if patch_text:
            print()
            print(patch_text)
        print(
            "\nSyntax and policy checks passed only means the patch is safe "
            "to review, not that it is correct. Nothing was applied."
            if result["ready_for_review"]
            else "\nNothing was applied."
        )

    return EXIT_OK if result["ready_for_review"] else EXIT_FINDINGS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="changepilot",
        description=(
            "Find which Python HTTP calls break when an OpenAPI spec changes, "
            "and get a migration plan. Static analysis only: your code is "
            "never executed or modified."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"changepilot {__version__}"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    analyze = subcommands.add_parser(
        "analyze",
        help="Compare two OpenAPI specs and find affected Python calls.",
    )
    analyze.add_argument("old_spec", help="Path to the old OpenAPI spec (YAML or JSON).")
    analyze.add_argument("new_spec", help="Path to the new OpenAPI spec (YAML or JSON).")
    analyze.add_argument(
        "project",
        nargs="?",
        default=".",
        help="Python project directory to scan (default: current directory).",
    )
    analyze.add_argument(
        "--json", action="store_true", help="Print the full report as JSON."
    )
    analyze.add_argument(
        "--all",
        action="store_true",
        help="Describe every change, including non-breaking ones.",
    )
    analyze.add_argument(
        "--fail-on",
        choices=FAIL_ON_CHOICES,
        default="breaking",
        help=(
            "When to exit with code 1: 'breaking' (any breaking API change, "
            "default), 'affected' (a breaking change that hits your code), "
            "or 'never'."
        ),
    )
    analyze.set_defaults(handler=_run_analyze)

    review = subcommands.add_parser(
        "review-patch",
        help="Preview and safety-check a proposed fix without applying it.",
    )
    review.add_argument("original", help="The current version of the file.")
    review.add_argument("proposed", help="A copy of the file with the proposed fix.")
    review.add_argument(
        "--filename",
        help="Name to show in the diff (default: the original file's name).",
    )
    review.add_argument(
        "--json", action="store_true", help="Print the full result as JSON."
    )
    review.set_defaults(handler=_run_review_patch)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return args.handler(args)
    except InputError as error:
        print(f"changepilot: error: {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR


if __name__ == "__main__":
    sys.exit(main())
