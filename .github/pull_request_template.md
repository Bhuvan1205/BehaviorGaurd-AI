## What this changes

<!-- One or two sentences. -->

## Why

<!-- Link an issue if there is one. -->

## How it was checked

- [ ] Backend starts (`uvicorn app.main:app`) and the changed endpoints work
- [ ] Frontend builds (`npm run build` in `frontend/`)
- [ ] If the model or features changed: evaluation re-run and numbers updated in `docs/EVALUATION.md` (never re-score the sealed test set to tune)
- [ ] No secrets, `.env` files or raw CERT data added
