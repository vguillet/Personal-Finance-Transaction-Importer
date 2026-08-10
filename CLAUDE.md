<!-- mdse:start -->
## mdse Project model

This repository's engineering project is represented as a **Project model**: typed JSON
instances under `.mdse/`, conforming to the mdse meta-model at
`~/.claude/mdse/meta-model/meta-model.md`. Prefer reading the model over re-deriving
context from source.

**Before answering questions about this project:** read `.mdse/model/overview.mdse-overview`
and `.mdse/model/architecture.mdse-architecture`. For a specific work item, read
`.mdse/work-items/<slug>/workitem.mdse-workitem` for its `status`, then the requirements,
design, decisions and tasks underneath it as needed. Status fields are authoritative —
do not infer progress from file existence.

**Before writing or editing code for an existing work item:** read that work item's
`design.mdse-design` and the relevant `Task` instances — they carry the contracts,
conventions and constraints the implementation must respect.

**Load the model before proposing anything new.** The model persists and accumulates —
new work extends it rather than starting over. Check `Project.workItems`, accepted
decisions, active constraints and `Product.nonGoals` before proposing a work item,
requirement or design; extend what exists instead of duplicating it, and surface any
contradiction rather than writing over it. An instance marked
`"provenance": "onboarded"` was reconstructed from the codebase by `/mdse:onboard`
rather than specified by a person — treat it as a reading to verify, not settled intent.

**For a new work item of meaningful size:** follow the mdse workflow rather than
freehanding it — `/mdse:requirements` → `/mdse:code-analysis` (optional) →
`/mdse:design_and_taskify` → `/mdse:implement --task <N>` → `/mdse:verify` →
`/mdse:reconcile`. Run `/mdse:help` for the full command reference.

**Picking work back up after a break:** run `/mdse:resume` instead of manually
re-running implement for each leftover task — it finds every pending or in-progress
task and drives it through to verify and reconcile automatically.

**Rules:**
- Do not write prose documents into `.mdse/` — it holds typed instances only.
- Do not delete an instance to remove it — set its `status` to `superseded`,
  `removed` or `abandoned` as its kind allows.
- Do not hand-edit an instance into a shape that violates its schema
  (`~/.claude/mdse/schemas/<kind>.schema.json`). Validate with
  `python3 ~/.claude/mdse/bin/mdse_validate.py .mdse` after writing.
<!-- mdse:end -->
