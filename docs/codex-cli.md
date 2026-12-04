# Local specification extraction with Codex CLI

Use `--runtime codex-cli` to run property extraction through `codex exec`.
Authentication belongs to the installed CLI: sign in with `codex login` before
starting the pipeline. SPECA does not read the CLI's credential files.

This runtime currently supports **01b and 01e with local specification
snapshots**. The existing `--runtime codex` selects the direct OpenAI API
runner; it does not use a signed-in Codex CLI session. Claude remains the
default runtime.

## Prepare inputs

From the repository root, install the Python dependencies with `uv sync`.
Create a new output directory containing:

```text
outputs/codex-example/
├── 01a_STATE.json
├── BUG_BOUNTY_SCOPE.json
└── inputs/
    └── access-policy.md
```

`access-policy.md` can contain a small specification such as:

```text
Only an authenticated administrator may update the access policy.
Every successful update must record the acting administrator and the new policy.
```

`01a_STATE.json` identifies the saved document. `url` is its stable source
identifier; `local_path` points to the snapshot to read. The example URL below
is a placeholder and will not be fetched:

```json
{
  "found_specs": [
    {
      "url": "https://example.invalid/access-policy",
      "title": "Example access policy",
      "status": "pending",
      "local_path": "outputs/codex-example/inputs/access-policy.md"
    }
  ]
}
```

Paths are resolved from the working directory. Every 01b input must have an
existing `local_path`. The input is passed through the worker context to the
subgraph-extractor procedure; a missing snapshot is an error.

`BUG_BOUNTY_SCOPE.json` defines the extraction scope. For an experiment with no
actual bounty program, make that explicit:

```json
{
  "program_name": "local-access-policy-experiment",
  "in_scope": ["Access-policy update rules in the supplied specification"],
  "out_of_scope": ["Implementation findings; no implementation is supplied"],
  "scope_notes": "Specification extraction only; no actual bug bounty program."
}
```

## Run

```bash
uv run python scripts/run_phase.py \
  --phase 01b 01e \
  --property-provider prompt \
  --runtime codex-cli \
  --workers 1 \
  --max-concurrent 1 \
  --output-dir outputs/codex-example
```

Use `--phase 01b 01e` rather than `--target 01e`: the latter also schedules
the unsupported discovery phase. Pass `--model` to choose a model explicitly;
otherwise the Codex CLI uses its configured default. Use a new output
directory for an independent run.

01b writes Mermaid graphs and `01b_PARTIAL_*.json`. 01e reads those artifacts
and writes `01e_PARTIAL_*.json`. Raw CLI JSONL events and the final assistant
message are stored under `logs/`. The runner requires both a successful CLI
exit and a `turn.completed` event before accepting results.

## Transport behavior and limits

- The runner uses `codex exec --json --sandbox workspace-write`, sends the
  prompt over stdin, and keeps the existing CLI configuration and managed
  permissions. It does not add permission-bypass flags.
- The 01b Claude Skill procedure is inlined into the worker prompt because
  Claude slash commands are unavailable in Codex. The 01e worker prompt is
  reused. A transport instruction limits the run to the supplied local
  sources and assigned outputs; it does not perform external research.
- Claude-specific MCP settings and environment overrides are not loaded by
  this transport. Codex owns its own tools and settings.
- Failed or incomplete turns stop the run without retrying or switching
  backends. A failed turn's partial files are not accepted as successful
  results. The per-batch wall-clock timeout is enforced.
- Token usage is present in raw CLI events, but SPECA dollar-cost accounting,
  cache-token limits, turn-count limits, and token-budget enforcement are
  not implemented for this transport.
- Output is a set of candidate properties, not proof that the specification
  is complete or the implementation is secure. Review inferred assumptions
  and source ambiguities before using the results for verification.

CLI reference: <https://developers.openai.com/codex/cli/reference>
