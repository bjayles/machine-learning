# Who can do what on AWS

The team's groups and their rights, in Terraform ([ADR-0003](../../docs/adr/0003-team-access-through-groups.md)).
It runs on the **management account**, apart from the projects: nobody who receives
access here can change it. Only the organisation's administrator applies it, from their
own machine, never CI.

| Layer | What it is | Where it's set |
|---|---|---|
| User | A person who signs in | The console (IAM Identity Center): this repo is public |
| Group | A job in the team | `main.tf` |
| Permission set | What that job may do, in the workloads account | `hdb-resale.tf`, one file per project |

| | `hdb-resale-data-scientist` | `hdb-resale-infra` |
|---|---|---|
| **For** | Developing the model | Managing the AWS resources with Terraform |
| **Can** | Read the data and stored models, log to and browse MLflow, open the demo | Change the project's resources and roles, under a ceiling; read its logs; open the demo |
| **Can't** | Write to the model storage, see or change any resource | Upload an image, change the demo's code, write to the model storage, create users |

Changing the code needs none of this: it goes through GitHub.

## Changing a group's rights

```bash
aws sso login --profile bjayles-admin
export AWS_PROFILE=bjayles-admin
terraform init                                  # once per clone
uv run --no-project --with boto3 check_rights.py   # what each group could do: read it
terraform plan                                  # what would change: read it
terraform apply                                 # the same plan, then asks for "yes"
```

`check_rights.py` asks AWS's simulator about each right that matters. It reads the files
here, so it checks a change before it's applied.

## Adding a person

1. In the console, signed in as administrator: **IAM Identity Center → Users → Add
   user**. They choose their own password and second factor from the email they get.
2. Add them to their group: **Groups → the group → Add users**.
3. They add a profile to `~/.aws/config`, with the start page and account number you give
   them privately:

   ```ini
   [sso-session bjayles]
   sso_start_url = <the start page>
   sso_region = ap-southeast-1
   sso_registration_scopes = sso:account:access

   [profile hdb-data-scientist]
   sso_session = bjayles
   sso_account_id = <the workloads account>
   sso_role_name = hdb-resale-data-scientist
   region = ap-southeast-1
   ```

   For the infra group, the same with `[profile hdb-infra]` and `sso_role_name =
   hdb-resale-infra`.

**When they leave:** disable, then delete their user. All their access goes with it; a
session already open ends within the hour.

## The first time

Terraform keeps its records in a bucket of the management account, which must exist
before it can run:

```bash
aws s3api create-bucket --bucket bjayles-access-terraform --region ap-southeast-1 \
  --create-bucket-configuration LocationConstraint=ap-southeast-1
aws s3api put-bucket-versioning --bucket bjayles-access-terraform \
  --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket bjayles-access-terraform \
  --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```
