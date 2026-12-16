# Knowledge-vault instructions

This workspace contains engineering guidance and the tools that route and
check it. These instructions govern work inside this vault.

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
- Policy maintenance or a rule lookup: start at `00 Maps/Policy Index.md`
  and open the relevant source section.

Load only routed context. If a selected row points to another map, follow
its applicable rows. Skip `Related` links by default. Revisit the route if
the task changes. Give delegated agents the relevant rules and scope.

## Vault contract

- Apply the `Mandatory acceptance` section of
  `10 Core/Workflow and Quality Gates.md` to every engineering change.
- **Required** and **Forbidden** rules are strict unless the user approves a
  documented change to the requirements. Prefer compatible repository conventions.
- Preserve unrelated vault notes.
- Python behavior changes require behavior tests and the narrowest checks plus
  `ruff`, `mypy`, and `basedpyright`. Never weaken quality configuration.
  Report skipped checks and risk.
- Bash behavior changes require behavior tests and the narrowest checks plus
  `bash -n`, ShellCheck, and `shfmt`. Never weaken quality configuration.
  Report skipped checks and risk.
- Keep rule wording in the owning note. Update the catalog and affected
  checks when a rule changes. A passing automated check covers only the
  behavior it tests. Review the remaining obligations against the source.
- Context maps control navigation. Source indexes control exact wording; record
  local judgment in [[Interpretation Notes]] or
  [[Bash Sources#Local interpretations]], as applicable.
