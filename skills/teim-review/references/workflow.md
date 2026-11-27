# Teim Review Workflow

This is the authoritative provider-neutral review workflow. All paths below
are relative to `skill_root`, the directory containing `SKILL.md`, unless an
absolute path is supplied. The target repository is a separate `project_dir`.

## Inputs

- `project_dir`, `output_dir`, and the requested review scope.
- Optional `execution_mode`: `local` (default) or `zuul`.
- Optional `inventory_file` for Zuul context.
- Optional prepared context paths: `zuul_context_file`, `commit_summary_file`,
  `project_guidelines_file`, `review_context_file`, and `changed_files_file`.
- Optional resource overrides: `style_guide_quick_rules`,
  `style_guide_comprehensive`, `finding_policy`, `knowledge_root`,
  `candidate_findings_schema`, `validated_findings_schema`, and `json_schema`.
  Defaults are the corresponding bundled references and schemas.
- Optional `candidate_findings_file` and `validated_findings_file`; defaults
  are the corresponding files under `output_dir`.
- Optional `findings_only` (default false) and `generate_html` (default true).

Resolve all paths to absolute paths and keep `project_dir` separate from
installed skill resources. Context preparation requires PyYAML; report scripts
use only the Python standard library. Select an available interpreter, record
its absolute path, and substitute it for `python3` below when needed. Provision
context-tool dependencies only within harness permissions, or report setup
failure. Never install the reviewed project's dependencies to execute it or
substitute model-authored context for deterministic preparation.

Schemas define model output contracts. Pass them to Claude's structured-output
interface when available and supply them to both roles. Do not pass schemas to
report-generation scripts or add runtime schema validators. Full schema
conformance is checked in tests.

## 1. Prepare Scope And Context

Create `output_dir`. If the caller supplies prepared context, verify and use it.
Missing supplied artifacts are errors; do not silently use a different scope.
Otherwise use the bundled scripts below. Commands show shell variables for
absolute `SKILL_ROOT`, `PROJECT_DIR`, and `OUTPUT_DIR`; quote their values.

Generate the changed file list:

```bash
python3 "$SKILL_ROOT/scripts/detect_changed_files.py" "$PROJECT_DIR" \
  --output "$OUTPUT_DIR/changed-files.txt"
```

- Default/latest-commit review uses the command above.
- Uncommitted review adds `--uncommitted-only` (staged, unstaged, and untracked).
- Branch review adds `--base-ref <branch>`. Resolve its merge-base with HEAD
  and use that same resolved base for context preparation.
- For a named commit, inspect that revision in a separate worktree and run the
  latest-commit flow there. Do not move the user's checkout or review HEAD as a
  substitute. Keep the requested output directory absolute.
- For incremental patchset reviews, CI can generate changed-line scope with
  `scripts/detect_changed_lines.py` using `--ref1`, `--ref2`, and `--output`.
  Pass that file as `--changed-lines` to normalization when available.
- Root commits require `--allow-root-commit` only when all tracked files are
  intentionally in scope. Report missing history rather than broadening scope.

Prepare the context (append `--inventory-file <absolute-path>` for Zuul, and
`--review-base <resolved-base> --scope-mode branch` for branch review):

```bash
python3 "$SKILL_ROOT/scripts/prepare_review_artifacts.py" \
  --project-dir "$PROJECT_DIR" --output-dir "$OUTPUT_DIR" \
  --changed-files "$OUTPUT_DIR/changed-files.txt" \
  --quick-rules "$SKILL_ROOT/references/quick-rules.md" \
  --comprehensive-guide "$SKILL_ROOT/references/comprehensive-guide.md" \
  --finding-policy "$SKILL_ROOT/references/finding-policy.md" \
  --knowledge-root "$SKILL_ROOT/references/knowledge" \
  --candidate-schema "$SKILL_ROOT/references/schemas/candidate-findings-schema.json" \
  --validated-schema "$SKILL_ROOT/references/schemas/validated-findings-schema.json"
```

Substitute resource overrides when supplied. The tool writes `zuul-context.md`,
`commit-summary.md`, `project-guidelines.md`, and `review-context.json`.
Read these artifacts and the target project's applicable instructions.
For uncommitted reviews, use the changed-files list, worktree diff, and
untracked file contents as the review scope; historical commit summaries are
background context only.

## 2. Generate Candidates

Execute `references/reviewer.md` once, in a supported subagent or the main
thread as described in `SKILL.md`. Keep delegated handoffs path-based: supply
resolved inputs and execution constraints, not a restatement of role or policy
rules. Use this compact shape with absolute paths:

```text
Execute the reviewer role at <reviewer.md>.
skill_root: <installed skill directory>
project_dir: <target repository>
review_context_file: <review-context.json>
changed_files_file: <changed-files.txt>
zuul_context_file: <zuul-context.md>
commit_summary_file: <commit-summary.md>
project_guidelines_file: <project-guidelines.md>
candidate_findings_schema: <candidate-findings-schema.json>
candidate_findings_file: <candidate-findings.json>
Use the exact prepared revision/baseline or supplied worktree scope.
Read the role's required policy and guidance in full.
Follow the review-only boundary at <SKILL.md>; do not delegate.
```

Include the selected artifact-tool interpreter and any caller-supplied scope,
execution permissions, or resource overrides. Pass resolved paths for the
finding policy, coding guidance, and knowledge when they differ from bundled
defaults. Keep supplied prepared-artifact paths; `review-context.json` does not
contain every path. Do not paste policy text or expand the packet into a second
role prompt.

The parent verifies prepared inputs and coordinates the roles; candidate
investigation belongs to the reviewer. Write `candidate-findings.json` before
starting validation, including an empty findings list when appropriate.
Require the policy's coverage statement in `context.review_basis` and confirm
required guidance reads. An empty list does not waive either role or its reads.

## 3. Validate Findings

Execute `references/validator.md` once with the candidates and the same context,
scope, and guidance. Reuse the compact handoff with the validator role path,
retain `candidate_findings_file` as input, and add `validated_findings_schema`
and `validated_findings_file` for its output contract and destination.
Write `validated-findings.json` conforming to
`references/schemas/validated-findings-schema.json`. The validator may reject or revise
candidates but must not introduce new findings.

Verify that both artifacts exist and that execution completed successfully.
Do not replace failed or missing results with an empty successful report. The
roles follow the supplied schemas; they must not devise validation tools.

If `findings_only` is true, return the validated findings object as the final
response and stop here. Also write both findings artifacts. This lets CI own
structured-output envelopes, report assembly, rendering, and publication.

## 4. Assemble, Normalize, And Render

For full local reviews, use deterministic tooling:

```bash
python3 "$SKILL_ROOT/scripts/build_review_report.py" \
  --validated-findings "$OUTPUT_DIR/validated-findings.json" \
  --review-context "$OUTPUT_DIR/review-context.json" \
  --output "$OUTPUT_DIR/review-report.raw.json"
python3 "$SKILL_ROOT/scripts/normalize_review_report.py" \
  --raw-report "$OUTPUT_DIR/review-report.raw.json" \
  --project-dir "$PROJECT_DIR" \
  --candidate-findings "$OUTPUT_DIR/candidate-findings.json" \
  --validated-findings "$OUTPUT_DIR/validated-findings.json" \
  --changed-files "$OUTPUT_DIR/changed-files.txt" \
  --output "$OUTPUT_DIR/review-report.json" \
  --diagnostics "$OUTPUT_DIR/review-validation.json"
```

Honor supplied artifact paths. Deleted files remain in review scope, but
anchors absent from `project_dir` are retained as HTML-only. `/COMMIT_MSG`
remains a supported synthetic anchor. Normalization requires
`--validated-findings`, including explicit accepted and rejected lists even
when empty. Missing or failed results are execution failures, not optional
diagnostics. Report scripts assemble and route data; they do not validate
schemas.
When HTML is requested:

```bash
python3 "$SKILL_ROOT/scripts/render_html_from_json.py" \
  "$OUTPUT_DIR/review-report.json" "$OUTPUT_DIR/review-report.html"
```

Report generation owns routing and statistics. The finding policy owns review
criteria, severity, confidence, and safe anchors. Do not duplicate or weaken it.
Publication to external services remains the caller's responsibility.

## Completion

Summarize scope, accepted/rejected counts, artifact paths, execution mode, and
material limits using the policy's coverage rules. Identify both subagents or
the capability or permission requiring main-thread fallback. Preserve coverage
in the saved report and HTML, not only the final reply.

Use these assessment labels without implying merge approval:

- `No findings`: a completed review accepted no findings. Distinguish zero
  candidates from all candidates rejected in the summary.
- `No retained findings`: publication filtering removed the remaining findings.
  This label does not establish review completion.
- `Incomplete`: completion evidence is missing. Failed execution remains an
  error, not a clean report.

## Interactive Follow-Up

Apply the finding policy's challenge-handling rules when a user questions a
finding. Answer the disputed premise directly, revisiting only the necessary
evidence. An explanation or example request retains the static-analysis
boundary. Provide a concise, paste-ready comment when requested, with a minimal
input example where useful and any material scope qualification preserved.
If a reassessment changes an accepted finding or its disposition, update the
candidate and validated artifacts as appropriate and regenerate any reports
already produced so the saved review agrees with the corrected conclusion.
