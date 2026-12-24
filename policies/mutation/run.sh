#!/bin/sh
# Keep the mutation workspace and generated notes outside the vault.
set -eu
for tool in uv uvx jq; do
  command -v "$tool" >/dev/null || {
    echo "Missing $tool" >&2
    exit 1
  }
done
interpreter=$(uv python find "${PYTHON:-$(command -v python3)}")
"$interpreter" --version
vault=$(pwd -P)
temp=$(cd "${TMPDIR:-/tmp}" && pwd -P)
case "$temp/" in "$vault/"*)
  echo 'Choose a TMPDIR outside the vault' >&2
  exit 1
  ;;
esac
work=$(mktemp -d "$temp/vault-mutation.XXXXXXXX")
echo "Mutation workspace: $work"
scripts=skills/route-vault-context/scripts
mkdir -p "$work/src" "$work/$scripts"
cp "$scripts/auto_route.py" "$scripts/vault_core.py" "$scripts/vault_router.py" "$work/src/"
cp "$scripts/python_rules.py" "$scripts/quality_gates.py" "$scripts/check_commands.py" "$work/src/"
cp "$scripts/task_routes.py" "$scripts/worktree_scope.py" "$work/src/"
cp "$scripts/policy_diff.py" "$work/src/"
cp "$scripts/test_auto_route.py" "$scripts/test_python_rules.py" "$work/$scripts/"
cp "$scripts/test_quality_gates.py" "$scripts/test_quality_hooks.py" "$work/$scripts/"
cp "$scripts/test_worktree_scope.py" "$work/$scripts/"
cp policies/mutation/pyproject.toml "$work/"
for dir in '00 Maps' '10 Core' '20 Frameworks' '30 Playbooks' '90 Sources'; do
  mkdir "$work/$dir"
  cp "$dir"/*.md "$work/$dir/"
done
requirements="$vault/policies/requirements-dev.txt"
cd "$work"
run_mutmut() {
  uvx --python "$interpreter" --with-requirements "$requirements" mutmut@3.10.0 "$@"
}
run_mutmut run --max-children 4
run_mutmut results >results.txt
run_mutmut export-cicd-stats
report=mutants/mutmut-cicd-stats.json
jq . "$report"
jq -e '(.killed + .survived) > 0 and .total == (.killed + .survived + .no_tests)' \
  "$report" >/dev/null || {
  echo 'Empty or incomplete mutation run' >&2
  exit 1
}
