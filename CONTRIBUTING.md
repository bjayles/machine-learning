# Contributing

How changes are made in this repo, whatever the project. Then read the project's own
guide: [HDB resale](projects/01-hdb-resale/CONTRIBUTING.md).

## Set up, once

You need [git](https://git-scm.com), [uv](https://docs.astral.sh/uv/) (it installs Python
for you) and the [GitHub CLI](https://cli.github.com), signed in with `gh auth login`.

```bash
gh repo clone bjayles/machine-learning && cd machine-learning
uv sync                      # for the notebooks in learning/
git config user.name "<your name>"
git config user.email "<your GitHub noreply address>"   # commits are public
uv tool install pre-commit
pre-commit install           # checks each commit: format, secrets, large files
```

The noreply address is in GitHub's [email settings](https://github.com/settings/emails); it
keeps your real one private.

Each project has its own environment and guide.

## Make a change

1. **Start a branch** from an up-to-date `main`: `git switch main && git pull && git
   switch -c <short-name>`. Nobody commits to `main` directly.
2. **Commit in small steps.** If the hooks change a file, look at the change, `git add` it
   and commit again. Don't skip them (`--no-verify`): CI runs the same checks.
3. **Open a PR:** `git push -u origin <short-name>`, then `gh pr create`. The description
   starts from a template: say what changes, why, and how you checked it.
4. **Wait for the checks.** All must pass to merge. If `main` moved meanwhile, `gh pr
   update-branch`.
5. **Merge.** The owners of sensitive files are asked for a review automatically
   ([CODEOWNERS](.github/CODEOWNERS)).

## Good to know

- **The repo is public.** Never commit data, passwords, account numbers or names of
  people. A leaked secret must be replaced, not only deleted: it stays in the history.
- **Decisions are written down** in `docs/adr/`, here for the whole repo and in each project
  for its own. Read the ones about what you change; add one when you make a choice that
  would surprise the next person.
- **Vocabulary:** each project has a `GLOSSARY.md` ([map](GLOSSARY-MAP.md)).
- **Work to do** is in the [issues](https://github.com/bjayles/machine-learning/issues).
