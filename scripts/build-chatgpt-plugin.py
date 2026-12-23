#!/usr/bin/env python3
"""Build an audited ChatGPT plugin from the canonical skills tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "targets" / "chatgpt"
NAME = "jeff-engineering-skills"
FRONTMATTER = re.compile(r"\A---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|\Z)")
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SEMVER = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_rel(name):
    p = PurePosixPath(name)
    require(str(p) == name and not p.is_absolute() and ".." not in p.parts
            and "\\" not in name and name not in ("", "."), f"Unsafe path: {name}")
    return p


def regular_files(directory):
    result = {}
    for folder, dirs, files in os.walk(directory, followlinks=False):
        for name in sorted(dirs + files):
            p = Path(folder) / name
            require(not p.is_symlink(), f"Symlink is not portable: {p}")
            require(p.is_dir() or p.is_file(), f"Not a regular file: {p}")
            if p.is_file():
                result[p.relative_to(directory).as_posix()] = p.read_bytes()
    return result


def discover(source):
    skills = source / "skills"
    require(skills.is_dir() and not skills.is_symlink(), "Missing regular skills directory")
    found = {}
    for bucket in sorted(skills.iterdir()):
        require(not bucket.is_symlink(), f"Symlink bucket: {bucket}")
        if not bucket.is_dir():
            continue
        for directory in sorted(bucket.iterdir()):
            require(not directory.is_symlink(), f"Symlink skill: {directory}")
            if directory.is_dir() and (directory / "SKILL.md").is_file():
                found[directory.relative_to(source).as_posix()] = directory
    # Do not silently skip nonstandard discovery layouts.
    actual = {p.parent.relative_to(source).as_posix() for p in skills.rglob("SKILL.md")}
    require(actual == set(found), f"Unexpected skill depth: {sorted(actual - set(found))}")
    return found


def frontmatter(data, where):
    require(len(data) <= 1024 * 1024, f"Skill exceeds 1 MiB: {where}")
    match = FRONTMATTER.match(data.decode("utf-8"))
    require(match is not None, f"Missing frontmatter: {where}")
    doc = yaml.safe_load(match[1])
    require(isinstance(doc, dict), f"Invalid YAML: {where}")
    for key in ("name", "description"):
        require(isinstance(doc.get(key), str) and doc[key].strip(), f"Missing {key}: {where}")
    return doc


def explicit_only(files, where):
    doc = frontmatter(files["SKILL.md"], where)
    flag = doc.get("disable-model-invocation", False)
    require(type(flag) is bool, f"Invalid disable-model-invocation: {where}")
    if "agents/openai.yaml" in files:
        sidecar = yaml.safe_load(files["agents/openai.yaml"])
        require(isinstance(sidecar, dict), f"Invalid agent sidecar: {where}")
        policy = sidecar.get("policy", {})
        require(isinstance(policy, dict), f"Invalid agent policy: {where}")
        implicit = policy.get("allow_implicit_invocation", True)
        require(implicit is None or type(implicit) is bool, f"Invalid invocation policy: {where}")
        iface = sidecar.get("interface")
        if iface is not None:
            require(isinstance(iface, dict) and all(
                isinstance(iface.get(k), str) and iface[k].strip()
                for k in ("display_name", "short_description")), f"Invalid skill interface: {where}")
        return flag or implicit is False
    return flag


def apply_edits(data, edits, where, fragments):
    lines = data.decode("utf-8").splitlines(keepends=True)
    result = []
    cursor = 0
    for e in edits:
        start, end = e["start"], e["end"]
        require(type(start) is int and type(end) is int and cursor <= start <= end <= len(lines),
                f"Invalid edit extent: {where}")
        require(isinstance(e["lines"], list) and all(isinstance(l, str) for l in e["lines"]),
                f"Invalid edit text: {where}")
        result.extend(lines[cursor:start])
        for line in e["lines"]:
            result.append(re.sub(r"@@([A-Z_]+)@@", lambda m: fragments[m[1]], line))
        cursor = end
    return "".join(result + lines[cursor:]).encode("utf-8")


def package(source, target, commit):
    policy = json.loads((target / "compatibility.json").read_text(encoding="utf-8"))
    require(policy["schemaVersion"] == 1, "Unknown compatibility policy version")
    classified = policy["skills"]
    fragments = policy["fragments"]
    discovered = discover(source)
    require(set(discovered) == set(classified),
            f"Compatibility review required: unclassified={sorted(set(discovered)-set(classified))}, "
            f"missing={sorted(set(classified)-set(discovered))}")
    version = json.loads((source / "package.json").read_text(encoding="utf-8"))["version"]
    require(isinstance(version, str) and SEMVER.fullmatch(version), "Expected a SemVer package.json version")
    manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
    require(manifest.get("$schema") == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
            "Invalid portable plugin manifest schema")
    require(manifest.get("name") == NAME, "Do not change the existing plugin identity")
    require("version" not in manifest, "Version belongs to package.json")
    require(0 < len(manifest["extensions"]["com.openai"]["interface"]["shortDescription"]) <= 30,
            "Invalid listing subtitle length")
    manifest["version"] = version
    archive = {"plugin.json": (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()}
    for filename in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        p = source / filename
        require(p.is_file() and not p.is_symlink(), f"Missing license/notice: {filename}")
        archive[filename] = p.read_bytes()
    names = set()
    rows = []
    explicit_count = 0
    for where, directory in sorted(discovered.items()):
        name = directory.name
        require(SKILL_NAME.fullmatch(name) and len(name) <= 64, f"Invalid name: {name}")
        require(name not in names, f"Duplicate skill name: {name}")
        names.add(name)
        rule = classified[where]
        status = rule["status"]
        rows.append((name, status, rule["reason"]))
        require(status in ("Preserved", "Adapted", "Adapted (limited)", "Excluded"), f"Invalid status: {where}")
        if status == "Excluded":
            continue
        files = regular_files(directory)
        observed = {p: sha(data) for p, data in files.items()}
        expected = rule["sourceFiles"]
        require(expected == observed,
                f"Compatibility review required: {where}; changed={sorted(k for k in observed.keys() & expected.keys() if observed[k] != expected[k])}, "
                f"added={sorted(observed.keys()-expected.keys())}, removed={sorted(expected.keys()-observed.keys())}")
        original = frontmatter(files["SKILL.md"], where)
        require(original["name"] == name, f"Source name does not match directory: {where}")
        was_explicit = explicit_only(files, where)
        for rel in rule["deleteFiles"]:
            safe_rel(rel)
            require(rel in files, f"Delete target missing: {where}/{rel}")
            del files[rel]
        for rel, edits in rule["edits"].items():
            safe_rel(rel)
            require(rel in files, f"Edit target missing: {where}/{rel}")
            files[rel] = apply_edits(files[rel], edits, f"{where}/{rel}", fragments)
        for rel, content in rule["addFiles"].items():
            safe_rel(rel)
            require(rel not in files and isinstance(content, str), f"Invalid addition: {where}/{rel}")
            files[rel] = content.encode("utf-8")
        doc = frontmatter(files["SKILL.md"], where)
        require(doc["name"] == name and "disable-model-invocation" not in doc,
                f"Nonportable skill name/frontmatter: {where}")
        require(was_explicit == explicit_only(files, where), f"Invocation policy changed: {where}")
        explicit_count += was_explicit
        for rel, data in files.items():
            safe_rel(rel)
            if rel.endswith(".json"):
                json.loads(data)
            if rel.endswith((".yaml", ".yml")):
                yaml.safe_load(data)
            archive[f"skills/{name}/{rel}"] = data
    count = sum(status != "Excluded" for _, status, _ in rows)
    require(count > 0, "Plugin must include at least one skill")
    report = [
        "# ChatGPT compatibility audit",
        "",
        f"Source commit: {commit}",
        f"Package version: {version}",
        f"Discovered {len(rows)} skills; included {count}; excluded {len(rows)-count}; explicit-only {explicit_count}.",
        "",
        "Compatibility policies were checked against audited source-file SHA-256 digests.",
        "Validation is static, not a live ChatGPT activation test.",
        "",
        "| Skill | Status | Adaptation or reason |",
        "|---|---|---|",
        *[f"| {n} | {s} | {why.replace('|', '/')} |" for n, s, why in rows],
        "",
        "No automatic deployment or source-repository modification was performed.",
    ]
    archive["AUDIT.md"] = ("\n".join(report) + "\n").encode("utf-8")
    return archive, version


def write_archive(files, output, version):
    output.mkdir(parents=True, exist_ok=True)
    filename = f"{NAME}-{version}.zip"
    path = output / filename
    # Stable ordering, metadata and stored bytes make reruns byte-identical.
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
        for name, data in sorted(files.items()):
            safe_rel(name)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if name.endswith(".sh") else 0o644)) << 16
            z.writestr(info, data)
    with zipfile.ZipFile(path) as z:
        require(z.testzip() is None and z.namelist() == sorted(files), "Archive verification failed")
        require(all(z.read(n) == data for n, data in files.items()), "Archive content mismatch")
    (output / f"{filename}.sha256").write_bytes(f"{sha(path.read_bytes())}  {filename}\n".encode())
    (output / "AUDIT.md").write_bytes(files["AUDIT.md"])
    print(f"Built and verified {path}")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--target", type=Path, default=TARGET)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-commit", help="Pinned commit; defaults to git HEAD")
    args = parser.parse_args()
    try:
        source = args.source.resolve()
        commit = args.source_commit or subprocess.check_output(
            ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        require(re.fullmatch(r"[0-9a-f]{40}", commit), "Invalid source commit SHA")
        output = args.output.resolve()
        require(not output.is_relative_to(source / "skills") and not output.is_relative_to(args.target.resolve()),
                "Output must be outside canonical skills and compatibility inputs")
        files, version = package(source, args.target.resolve(), commit)
        write_archive(files, output, version)
    except (ValueError, KeyError, OSError, yaml.YAMLError, subprocess.CalledProcessError) as error:
        print(f"ChatGPT package failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
