# Termux: publish to iqonli/msst-gha and run the Actions checks

1. Download `msst-gha-source-2026-12-01.zip` from ChatGPT into the Android **Download** folder.
2. In Termux, run (storage permission may be requested):

```bash
pkg update -y && pkg install -y git gh unzip python
termux-setup-storage
mkdir -p ~/projects && cd ~/projects
unzip -o ~/storage/downloads/msst-gha-source-2026-12-01.zip
cd msst-gha
bash tools/publish_termux.sh
```

The script verifies that `gh` is logged in as **iqonli** (launches `gh auth login` if needed), runs portable local tests, creates the new **public** repository, commits all source and five workflows, and pushes `main`. It refuses to overwrite an existing repository. If the ZIP is stored under a different name or location, adjust the `unzip` path. Android's `Download` directory may instead be reachable as `/sdcard/Download/`.

## Inspect the repo and Actions configuration

```bash
gh repo view iqonli/msst-gha --json name,visibility,defaultBranchRef --jq '{name,visibility,defaultBranch:.defaultBranchRef.name}'
gh workflow list -R iqonli/msst-gha --all
gh api repos/iqonli/msst-gha/actions/permissions --jq '{enabled:.enabled,allowed_actions:.allowed_actions}'
```

The last API may require admin access to repository settings. If Actions are disabled, the repository owner can enable them with:

```bash
gh api -X PUT repos/iqonli/msst-gha/actions/permissions -F enabled=true -f allowed_actions=all
```

Alternatively visit **Settings → Actions → General** and enable Actions. The workflow token only needs **Contents: read**; there is no reason to enable write permissions. The workflow definitions are committed to `main`, required for the manual-dispatch UI.

## Trigger the workflows

```bash
# Syntax/manifests/Actions config; no model download, no C++ compile
gh workflow run self-check.yml -R iqonli/msst-gha --ref main

# C++/GGML build smoke check (also runs automatically on initial push)
gh workflow run build.yml -R iqonli/msst-gha --ref main

# All four original models: verified download, GGUF conversion, short real inference
gh workflow run models.yml -R iqonli/msst-gha --ref main

# CPU allocator benchmark, one model
gh workflow run benchmark.yml -R iqonli/msst-gha --ref main -f model=resurrection -f seconds=10

# User audio (replace with a direct public link)
gh workflow run separate.yml -R iqonli/msst-gha --ref main \
  -f audio_url='https://example.com/song.flac' \
  -f model=resurrection -f output_format=flac -f overlap=auto -F turbo_malloc=true
```

`audio_url` is a placeholder; pass an actual audio file URL, not a sharing web page. `separate.yml` also supports `anvuew`, `frazer`, `leap-xe`.

## View logs and download results

```bash
gh run list -R iqonli/msst-gha -L 10
gh run list -R iqonli/msst-gha --workflow self-check.yml -L 5
gh run watch -R iqonli/msst-gha
# or watch a specified run ID:
# gh run watch 123456789 -R iqonli/msst-gha --exit-status
# gh run view 123456789 -R iqonli/msst-gha --log-failed
# gh run download 123456789 -R iqonli/msst-gha -D ~/storage/downloads/msst-results
```

## Update the same repository later

From its working directory:

```bash
cd ~/projects/msst-gha
git add -A
git commit -m 'Update MSST-Actions'
git push origin main
```

## Scope and limitations

`self-check.yml` validates structure, YAML, model hashes, Python and Shell syntax. It **does not** prove GGML compiles or that the four real model checkpoints perform valid inference; `build.yml` and `models.yml` are separate required checks. The source archive does not include upstream GGML/BSRoformer.cpp checkout or model weights. The Actions runner downloads the pinned upstream commits at runtime.
