# People get AWS access through groups, described apart from the projects

Rights go to groups, never to a person: `hdb-resale-data-scientist` develops the model, `hdb-resale-infra` manages the project's AWS resources. IAM Identity Center turns each group's permission set into a role that its members borrow for an hour. The groups and their rights are described in Terraform, in `infra/access/`, which runs on the management account (ADR-0002) with records of its own.

**Whoever receives access must not be able to change who has access.** That is why this Terraform is apart from the projects' own, which the infra group runs, and why only the organisation's administrator applies it.

## The two groups

- **Data scientists** can change anything about the model, as code on GitHub. On AWS they read the data and log to MLflow; they can't write to the model storage, since CI makes and stores what ships (HDB ADR-0015).
- **Infra** applies the project's Terraform, which creates roles for the workflows. Creating roles is a way up: one could create a role with every right, and borrow it. So they may only give rights to roles that carry a **permissions boundary**, a ceiling on what the role can ever do, and they can't change that ceiling (`hdb-resale-boundary`, in the project's `boundary.tf`).

## Considered Options

- **Groups made by hand in the console.** Quickest, but no review and no history, where they matter most.
- **In the project's Terraform**, by delegating Identity Center to the workloads account. One sign-in and one place, but the infra group could then reach its own rights.
- **An account just for identity.** What larger organisations do; too much for two groups.
- **Infra as a full administrator.** Simple, but not least privilege: every project in the account would be exposed.
- **CI applies Terraform after review**, and infra only plans. Stronger, to adopt if several people change the infrastructure every week: today it would be a workflow with strong rights, for a few changes a year.

## Consequences

- The ceiling stops infra from becoming administrator, not from misusing the project on purpose: whoever manages the workflows' roles can create one that deploys. AWS's activity log (CloudTrail) would show it; letting CI apply is what would close it.
- Changes to the ceiling, and to GitHub's identity on AWS, need an administrator.
- Adding a new data source to the storage needs an administrator, which gives a chance to check its licence and quality.
- Who is in each group is set in the console, as the repo is public.
