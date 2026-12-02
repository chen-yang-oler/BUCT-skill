"""Check an existing case result and its editable deliverables."""
import argparse
import json
from pathlib import Path
from case_output import file_in, inspect, read


def check(case, result, root=None):
    """Run contract and deliverable validation on an in-memory case and result dictionary."""
    inspection_report = inspect(case=case, result=result, root=Path(root or ".").resolve())
    return inspection_report["errors"], [inspection_report["manual_review"]]


def build_arg_parser():
    """Construct the CLI argument parser for final case verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--artifact", action="append", default=[])
    parser.add_argument("--path-field", action="append", default=[])
    return parser


def main():
    """CLI entrypoint for validating an existing case result and any explicit artifacts."""
    cli_parser = build_arg_parser()
    parsed_args = cli_parser.parse_args()
    try:
        output_root = parsed_args.result.resolve().parent
        report = inspect(
            case=read(path=parsed_args.case),
            result=read(path=parsed_args.result),
            root=output_root,
            path_fields=parsed_args.path_field,
        )
        for artifact_name in parsed_args.artifact:
            try:
                file_in(root=output_root, name=artifact_name)
            except ValueError as exc:
                report["errors"].append(str(exc))
        print(json.dumps({"errors": report["errors"], "manual_checks": [report["manual_review"]]}, ensure_ascii=False))
        return 1 if report["errors"] else 0
    except Exception as exc:
        cli_parser.exit(2, str(exc) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
