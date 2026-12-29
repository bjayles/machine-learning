#!/usr/bin/env bash
# Was this dvc.lock made by CI? Fails unless GitHub signed a statement saying that a
# workflow of this repo, running from main, produced exactly this file (its "seal", or
# attestation: project ADR-0015). dvc.lock holds the fingerprints of everything that
# ships, so its seal covers them all. Needs the GitHub CLI and GH_TOKEN.
#
#   .github/scripts/hdb-resale-check-seal.sh projects/01-hdb-resale/dvc.lock
set -euo pipefail

# Only these workflows may sign. hdb-resale-results isn't one of them, on purpose: its
# first half runs code from a PR, and only the publishing half may sign.
signers='^https://github\.com/bjayles/machine-learning/\.github/workflows/hdb-resale-(publish|retrain|upkeep)\.yml@refs/heads/main$'

if gh attestation verify "$1" --repo bjayles/machine-learning \
    --cert-identity-regex "$signers" --source-ref refs/heads/main \
    --deny-self-hosted-runners; then
  echo "Sealed: CI made this dvc.lock."
else
  echo "::error::This dvc.lock has no valid seal: it wasn't made by CI. Start the hdb-resale-results workflow on the PR."
  exit 1
fi
