#!/usr/bin/env python3
"""Record a human-reviewed ChatGPT skill directory as sparse compatibility edits.

This does not audit instructions or write a plugin. Review the source and
intended output separately before calling it.
"""
import argparse
import difflib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("build_chatgpt_plugin", HERE / "build-chatgpt-plugin.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill", help="Canonical relative skill directory (skills/bucket/name)")
    parser.add_argument("reviewed", type=Path, help="Directory with the reviewed, intended output")
    parser.add_argument("--status", choices=["Preserved", "Adapted", "Adapted (limited)"], required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--source", type=Path, default=builder.ROOT)
    parser.add_argument("--policy", type=Path, default=builder.TARGET / "compatibility.json")
    args = parser.parse_args()
    source = args.source.resolve()
    discovered = builder.discover(source)
    builder.require(args.skill in discovered, "Skill is not a canonical discovered source")
    original = builder.regular_files(discovered[args.skill])
    reviewed = builder.regular_files(args.reviewed.resolve())
    name = discovered[args.skill].name
    builder.require(builder.frontmatter(reviewed["SKILL.md"], name)["name"] == name, "Name mismatch")
    builder.require(builder.explicit_only(original, name) == builder.explicit_only(reviewed, name),
                    "Invocation policy changed")
    policy = json.loads(args.policy.read_text(encoding="utf-8"))
    fragments = policy["fragments"]
    edits = {}
    for rel in sorted(original.keys() & reviewed.keys()):
        if original[rel] == reviewed[rel]:
            continue
        before = original[rel].decode("utf-8").splitlines(keepends=True)
        after = reviewed[rel].decode("utf-8").splitlines(keepends=True)
        operations = []
        for tag, start, end, a, b in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            lines = after[a:b]
            for fragment, value in sorted(fragments.items(), key=lambda pair: -len(pair[1])):
                lines = [line.replace(value, f"@@{fragment}@@") for line in lines]
            operations.append({"start": start, "end": end, "lines": lines})
        builder.require(builder.apply_edits(original[rel], operations, rel, fragments) == reviewed[rel],
                        f"Generated edits do not reproduce {rel}")
        edits[rel] = operations
    policy["skills"][args.skill] = {
        "status": args.status,
        "reason": args.reason,
        "sourceFiles": {k: builder.sha(v) for k, v in sorted(original.items())},
        "deleteFiles": sorted(original.keys() - reviewed.keys()),
        "addFiles": {k: reviewed[k].decode("utf-8") for k in sorted(reviewed.keys() - original.keys())},
        "edits": edits,
    }
    policy["skills"] = dict(sorted(policy["skills"].items()))
    args.policy.write_text(json.dumps(policy, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"Recorded reviewed compatibility inputs for {args.skill}; run packaging tests before release.")


if __name__ == "__main__":
    main()
