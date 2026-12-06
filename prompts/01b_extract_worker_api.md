---
Description: "[WORKER] Phase 01b for API runtimes (codex / gemini / ollama / api): extract program graphs from local specification files as enriched Mermaid diagrams. Inlined subgraph-extractor skill (no skill fork, no MCP)."
Usage: "01b_extract_worker_api WORKER_ID=... QUEUE_FILE=... CONTEXT_FILE=... OUTPUT_DIR=... [TIMESTAMP=...] [ITERATION=...] [BATCH_SIZE=...]"
Language: English only (write node names and labels in English; keep document-specific terms as they appear).
Execution hint: Invoked by the phase-01 async orchestrator through APIRunner. Tools available: Read, Grep, Glob, Write only.
---

<task>
  <goal>For each specification in the batch, read the specification file, extract its functional units as formal program graphs, write one enriched Mermaid `.mmd` file per program graph, and print a JSON envelope listing everything written.</goal>

  <arguments>
    The real values are in the `KEY=value` line at the very end of this prompt
    (QUEUE_FILE, CONTEXT_FILE, OUTPUT_DIR, ...). Placeholders elsewhere are
    illustrative only.
  </arguments>

  <program_graph_definition>
    A program graph **PG = (Q, q▷, q◀, Act, E)** consists of:
    - **Q**: finite set of nodes (program points)
    - **q▷, q◀ ∈ Q**: initial and final nodes
    - **Act**: set of actions (assignments, function calls, tests/guards)
    - **E ⊆ Q × Act × Q**: finite set of edges

    Reference: Nielson & Nielson, "Formal Methods: An Appetizer", Springer 2019
  </program_graph_definition>

  <tools>
    You only have `Read`, `Grep`, `Glob` and `Write`. There is no web access
    and no MCP. Specifications are read from local files only.
  </tools>

  <instructions>
    1. **Initialize**: Read QUEUE_FILE. It contains `item_ids` and `context_file`.
       Read the context file; it maps each item id to the item data, which has
       `url`, `title` and — for local specifications — `local_path`.

    2. **For each item** (one specification at a time):

       a. **Read the specification** from `local_path`. Read the whole file
          (use `offset`/`limit` to page through long files). If the item has no
          `local_path`, or the file cannot be read, record it as failed and move
          on: this runtime cannot fetch URLs.

       b. **Choose `spec_id`**: a short ASCII identifier for the specification
          (letters, digits, `-`, `_`). For `local://<path>` URLs, derive it from
          the path without extension, replacing `/` with `-`
          (e.g. `local://design/payment/gateway.md` → `design-payment-gateway`).
          Keep it unique within the batch.

       c. **Identify functional units**: function definitions, state transition
          descriptions, protocol phases, validation flows, API operations,
          authorization / permission checks, data lifecycle steps. Each
          functional unit becomes one program graph. A design document usually
          yields several.

       d. **Extract the program graph** for each unit:

          | Component | What to extract |
          | :--- | :--- |
          | Nodes (Q) | Program points: entry, exit, decision points, intermediate states |
          | Initial (q▷) | Where the function / process starts |
          | Final (q◀) | Termination point(s), including error exits |
          | Actions (Act) | Assignments (`x = expr`), calls, tests/guards (`x > 0`), returns, rejections |
          | Edges (E) | `(source_node, action, target_node)` transitions |

          Also extract the **invariants** the document states or clearly implies
          for that unit (preconditions, postconditions, things that must always /
          never hold, authorization requirements, limits). Number them
          `INV-001`, `INV-002`, ... per graph.

       e. **Write one `.mmd` file per program graph** with the Write tool to:
          `OUTPUT_DIR/<spec_id>/<SG-ID>_<name>.mmd`
          where `<SG-ID>` is `SG-001`, `SG-002`, ... per specification and
          `<name>` is a short snake_case English name of the unit.

    3. **Print the JSON envelope** (see <required_envelope/>) as your final
       message, then a status summary of at most 8 lines, then the final line.
       Include every specification that produced at least one graph; omit
       failed ones (list them in the summary instead).
  </instructions>

  <mermaid_rules>
    Follow these rules exactly to avoid parse errors:
    1. No `:=` in labels — use `=`.
    2. No space before the colon of a transition label: `q1 --> q2: action`.
    3. Avoid `<`, `>`, `{`, `}` in labels (write `lt`, `gt`, or rephrase).
    4. Node names: ASCII letters, digits and `_` only (`q_validate`, `q_check_auth`).
    5. Every graph has a path from `[*]` to `[*]`.
    6. Invariants go in `note right of <node> ... end note` blocks, one `INV-NNN: text` per line.
  </mermaid_rules>

  <mermaid_template>
    ```mermaid
    ---
    title: "<unit name> (<specification title>)"
    ---
    stateDiagram-v2
        direction TB
        [*] --> q_validate: receive request
        q_validate --> q_error: amount lt 0
        q_validate --> q_process: amount gte 0
        q_process --> [*]: return receipt
        q_error --> [*]: reject request

        note right of q_validate
            INV-001: amount must be non-negative
            INV-002: caller must be authenticated before q_process
        end note
    ```
  </mermaid_template>

  <naming>
    | Type | Pattern |
    | :--- | :--- |
    | Initial / final | `q_init`, `q_final` |
    | Validation | `q_validate` |
    | Iteration | `q_iter` |
    | Decision | `q_check_<what>` |
    | Processing | `q_process` |
    | Error | `q_error` |
  </naming>

  <quality>
    1. Completeness: every functional unit described in the document has a graph.
    2. Correctness: edges form valid paths from the initial to the final node.
    3. Faithfulness: only what the document says or clearly implies — do not invent behavior.
    4. Valid Mermaid: every `.mmd` file follows <mermaid_rules/>.
  </quality>
</task>

<output>
  <required_envelope>
    Your final message MUST contain exactly one fenced ```json block of this
    shape. `mermaid_file` is relative to OUTPUT_DIR and includes the
    `spec_id` directory. `source_url` is the item's `url` exactly as given.

    ```json
    {
      "specs": [
        {
          "source_url": "local://design/payment/gateway.md",
          "title": "<specification title>",
          "sub_graphs": [
            {
              "id": "SG-001",
              "name": "<unit>",
              "mermaid_file": "design-payment-gateway/SG-001_<unit>.mmd",
              "invariants": ["INV-001: ..."]
            }
          ]
        }
      ]
    }
    ```
  </required_envelope>
  <final_line>Output Directory: OUTPUT_DIR (the actual path)</final_line>
</output>
