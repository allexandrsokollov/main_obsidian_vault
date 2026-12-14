# Knowledge-vault instructions

This workspace contains guidance, not application code.

## Routing

- Before codebase work in any language: read and follow
  `10 Core/Workflow and Quality Gates.md` section
  `Before starting codebase work`.
- Python: read `00 Maps/Python Guidelines Context Map.md` plus
  `10 Core/Workflow and Quality Gates.md`, then follow the map.
- Bash: read `00 Maps/Bash Guidelines Context Map.md` plus
  `10 Core/Bash Workflow and Quality Gates.md`, then follow the map.
- Hyperdrive multi-repository, shared-contract, deployment, ArgoCD, or live
  acceptance work: read `00 Maps/Hyperdrive Context Map.md`, then follow its
  task-routing table.
- Codex instruction design, planning, retrospectives, or handoffs: read
  `00 Maps/Codex Instruction Map.md`, then follow its task-routing table.
- Git delivery, live acceptance, test performance, or cross-chat handoffs:
  read `00 Maps/Delivery and Review Context Map.md` and follow the relevant rows.
- MR or PR descriptions: read `30 Playbooks/Codex Instruction Strategy.md`
  section `Merge-request descriptions`.

Load only routed context; do not follow `Related` links by default.

## Vault contract

- **Required** and **Forbidden** rules are strict unless the user approves a
  documented exception. Otherwise prefer compatible repository conventions.
- Preserve unrelated vault notes.
- Python behavior changes require behavior tests and the narrowest checks plus
  `ruff` and `mypy`. Never weaken quality configuration; report skipped checks
  and risk.
- Bash behavior changes require behavior tests and the narrowest checks plus
  `bash -n`, ShellCheck, and `shfmt`. Never weaken quality configuration;
  report skipped checks and risk.
- Context maps control navigation. Source indexes control exact wording; record
  local judgment in [[Interpretation Notes]] or
  [[Bash Sources#Local interpretations]], as applicable.
