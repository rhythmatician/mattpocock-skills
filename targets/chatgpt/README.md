# ChatGPT packaging target

The canonical source is still the bucketed `skills/` tree. The ChatGPT target is independent of the existing Changesets release and Claude/Codex installation flow. It contains the compatibility decisions for the initial personal ChatGPT plugin, including eligible misc and in-progress skills explicitly selected for that edition.

## Release

On GitHub, open Actions, choose **Package ChatGPT plugin**, select **Run workflow**, and select the reviewed branch or tag. There are no push or schedule triggers, no write-scoped token, and no account deployment. GitHub requires a workflow to exist on the default branch before this manual dispatch is available.

Download the `chatgpt-plugin-<commit SHA>` artifact from the successful run. It contains:

- `jeff-engineering-skills-<package.json version>.zip`, the actual portable plugin ZIP;
- the matching SHA-256 checksum;
- `AUDIT.md`, with the exact source commit, classification, and limitations.

The outer Actions artifact ZIP is not the plugin ZIP. Deploy the inner ZIP using an authorized ChatGPT plugin update, retaining the existing plugin identity. No personal account credential or plugin ID is part of the release workflow. Release assets, account deployment, and scheduled synchronization are deliberately out of scope here.

## Run locally

Use Python 3.12 (or compatible), with PyYAML 6.0.3:

```sh
python -m pip install PyYAML==6.0.3
python scripts/build-chatgpt-plugin.test.py
python scripts/build-chatgpt-plugin.py --output /tmp/chatgpt-plugin
```

Use a fresh checkout at the intended commit; the default source commit is Git HEAD. The workflow checks out the selected ref without preserving Git credentials. All files in the artifact are generated from the checkout. The version is taken from `package.json`; the plugin name is stable across releases. The ZIP uses sorted entries, fixed metadata, and uncompressed data so identical source, policy, version, and commit produce identical bytes.

## Review a compatibility change

`compatibility.json` classifies every actual skill by canonical relative directory. Excluded skills are never packaged; they remain available to their original harness. For included skills, `sourceFiles` records SHA-256 digests of the input files, and `edits` records sparse, zero-based, half-open line splices (including line endings) against those exact inputs. Shared portability instructions live in `fragments`; `@@NAME@@` in an inserted line expands the named fragment. `addFiles` and `deleteFiles` describe exceptional component changes explicitly.

A changed or newly discovered input is a compatibility-review gate, not a request to blindly regenerate hashes. Review the new source for host dependencies, invocation policy and supporting references; update the corresponding digests and splices against the new input after reviewing the intended output. Use the following procedure:

1. Read the affected source files and review the previous target policy.
2. Classify the skill as Preserved, Adapted, Adapted (limited), or Excluded and explain the reason.
3. For included skills, compare exact source files with the intended ChatGPT versions. Update `sourceFiles` with SHA-256 of the exact bytes (a clean checkout with LF line endings), and update sparse splices, additions or deletions as needed. The existing shared fragments should be reused.
   To record an explicitly reviewed intended output directory instead of maintaining line offsets by hand:

   ```sh
   python scripts/refresh-chatgpt-skill-review.py skills/engineering/to-spec /tmp/reviewed-to-spec --status Adapted --reason "Reviewed connector adaptation"
   ```

   The helper only records the reviewed delta and pins its inputs; it does not infer compatibility or deploy anything. For a new excluded skill, add an explicit classification and reason to the policy.
4. Run the tests and the build, inspect the generated audit and changed ZIP entries, and only then dispatch the manual release.

The build fails on missing classifications, changed inputs, unsafe file paths, duplicate names, malformed manifest/frontmatter/sidecar metadata, changed explicit-only invocation policy, and archive integrity failures. It does not certify skill activation or runtime behavior in ChatGPT. The initial adaptations are the ones already audited and uploaded to the personal plugin; review future changes before deployment.
