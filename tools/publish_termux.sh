#!/data/data/com.termux/files/usr/bin/bash
# Run from the unpacked msst-gha/ directory in Termux.
# Create iqonli/msst-gha and push the current source once.
set -euo pipefail
cd "$(dirname "$0")/.."
repo='iqonli/msst-gha'
for cmd in gh git python3; do
  command -v "$cmd" >/dev/null || { echo "Missing $cmd; run: pkg install -y git gh python" >&2; exit 2; }
done
if ! gh auth status >/dev/null 2>&1; then
  echo 'GitHub CLI needs an account connection. Follow the browser instructions.'
  gh auth login -h github.com -p https --web
fi
user="$(gh api user --jq '.login')"
if [[ "$user" != 'iqonli' ]]; then
  echo "Authenticated as '$user', but requested owner is 'iqonli'." >&2
  echo 'Use: gh auth switch -h github.com   (or gh auth login)' >&2
  exit 3
fi
if gh repo view "$repo" >/dev/null 2>&1; then
  echo "$repo already exists. Refusing to create over it or overwrite it." >&2
  echo 'For an existing repository, clone it and copy this package into that working copy.' >&2
  exit 4
fi
if [[ -d .git ]]; then
  echo 'This directory already has a .git folder; use a fresh unpacked package.' >&2
  exit 5
fi
for file in .github/workflows/self-check.yml .github/workflows/build.yml .github/workflows/models.yml .github/workflows/separate.yml .github/workflows/benchmark.yml models.json CMakeLists.txt; do
  [[ -f "$file" ]] || { echo "Missing $file; check the ZIP extraction." >&2; exit 6; }
done
# The package self-check is available on GitHub Actions; the local unit tests
# are standard-library Python and can be run on ARM64 Termux before upload.
python3 -m unittest discover -s tests -v
for script in tools/*.sh; do bash -n "$script"; done

gh auth setup-git
git init -b main
if [[ -z "$(git config user.name || true)" ]]; then git config user.name iqonli; fi
if [[ -z "$(git config user.email || true)" ]]; then
  uid="$(gh api user --jq '.id')"
  git config user.email "${uid}+iqonli@users.noreply.github.com"
fi
git add -A
git commit -m 'Initial CPU-only four-model Actions implementation'
gh repo create "$repo" --public --description 'CPU-only BS-Roformer audio separation via GitHub Actions' --source=. --remote=origin --push
printf '\nPublished https://github.com/%s\n' "$repo"
printf 'Next: gh workflow list -R %s --all\n' "$repo"
printf 'Self-check: gh workflow run self-check.yml -R %s --ref main\n' "$repo"
