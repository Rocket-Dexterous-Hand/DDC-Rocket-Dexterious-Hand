#!/usr/bin/env bash
set -euo pipefail

skill_dir=${KIMI_CODE_HOME:-$HOME/.kimi-code}/skills/s600-control-link
for file in SKILL.md references/architecture.md references/acceptance.md references/mavlink.md; do
  if [[ ! -s "$skill_dir/$file" ]]; then
    printf 'Missing Skill file: %s\n' "$skill_dir/$file" >&2
    exit 1
  fi
done
python3 - "$skill_dir/SKILL.md" <<'PY'
from pathlib import Path
import sys

text = Path(sys.argv[1]).read_text()
assert text.startswith("---\n")
frontmatter = text.split("---\n", 2)[1]
for field in ("name: s600-control-link", "description:", "whenToUse:"):
    assert field in frontmatter, field
print("s600-control-link Skill structure: OK")
PY
