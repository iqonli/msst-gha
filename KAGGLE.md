# Kaggle GPU backend

Existing CPU workflow stays untouched. New Kaggle GPU workflow: [Separate audio (Kaggle GPU)](https://github.com/iqonli/msst-gha/actions/workflows/separate-kaggle.yml).

## First-time setup

1. Kaggle account iqonli must be phone-verified and have permission to run a T4 GPU. Existing notebook: https://www.kaggle.com/code/iqonli/msst-gha-gpu
2. GitHub Actions Secret: KAGGLE_API_TOKEN. Use Kaggle's current API token, not a plaintext value in source files.
3. Optional repository variable: KAGGLE_USERNAME (defaults to iqonli).
4. Run [Kaggle API preflight](https://github.com/iqonli/msst-gha/actions/workflows/kaggle-preflight.yml). An API success does not prove GPU quota or availability.
5. Upload input audio only where you have permission to store and process it; a private Kaggle dataset is still stored on Kaggle's servers.

## How to run

Use root issue.txt (one URL per line), and/or the extra audio_url input in the GitHub Run workflow form. Existing aria2 and 7-Zip preparation handles common audio formats and multipart archives. Signed QQ-style URLs with ?filename=ABDM.zip are recognized.

The submitter creates a **new private Kaggle Dataset** named iqonli/msst-gha-input-RUN_ID, then starts a **new private Kaggle Script** named iqonli/msst-gha-gpu-RUN_ID. It does not alter your existing msst-gha-gpu interactive notebook.

Kaggle uses the original BS-Roformer CKPT and YAML from MSSTmodelBackup Releases, with SHA-256 verification and PyTorch CUDA (not GGUF CPU). It defaults to Resurrection, overlap 4, chunk auto, 1 GPU, two output stems, FLAC level 12, save Artifacts. Batch Files 2 schedules distinct tracks across two T4 GPUs; it does not split an individual model over two cards.

The model emits 32-bit float WAVs as intermediates. Final FLAC/MP3 sample rate is never greater than min(source Hz, model Hz). Selected audio stems and a manifest are bundled for transfer back to GitHub.

## Output and recovery

When Kaggle finishes, GitHub automatically downloads the result archive, checks relative paths and file sizes, and saves it in GitHub Artifacts and/or Releases per the form checkboxes. Releases in this public repository are PUBLIC; do not select Release publishing for audio you are not authorized to redistribute.

Immediately after Kaggle submission, the workflow saves a small kaggle-state-RUN_ID Artifact with 14-day retention. If the original GitHub wait times out or is cancelled, choose [Recover Kaggle GPU results](https://github.com/iqonli/msst-gha/actions/workflows/kaggle-collect.yml) and enter the ORIGINAL Kaggle GPU GitHub Actions Run ID to retrieve already-completed GPU results.

Cancelling the GitHub workflow does not stop a GPU Notebook already running on Kaggle. Private Kaggle Datasets and Scripts are left in the user's account; users can delete them manually when no longer needed.

## Current validation status

- Verified on GitHub Actions: API authentication via supplied Secret, without allocating GPU.
- Unit-tested: metadata, private Dataset input copying, per-run Kernel configuration, status parser and result ZIP validation.
- NOT YET tested: real Kaggle CUDA execution with four checkpoint files, model inference output, memory usage and end-to-end transfer. Wait for a test GPU run before treating this backend as validated.

