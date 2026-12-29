"""Check what each group could do, with AWS's own simulator: nothing is created or changed.

    AWS_PROFILE=bjayles-admin uv run --with boto3 check_rights.py

Reads the policies from the Terraform files here (after `terraform init`), so it also
works on a change that isn't applied yet. Add a line below when a right matters.
"""

import json
import re
import subprocess
import sys
import tempfile

import boto3

BUCKET = "arn:aws:s3:::bjayles-machine-learning"
FILES = f"{BUCKET}/hdb-resale/files/md5/ab/cdef"
RUNS = f"{BUCKET}/hdb-resale/mlflow/1/model.pkl"
STATE = f"{BUCKET}/hdb-resale/terraform/demo.tfstate"


def planned_policies() -> dict[str, str]:
    """Each group's policy as a plan would leave it: {group: policy in JSON}."""
    with tempfile.TemporaryDirectory() as folder:
        plan = f"{folder}/plan"
        for command in (
            ["terraform", "plan", "-input=false", "-lock=false", f"-out={plan}"],
            ["terraform", "show", "-json", plan],
        ):
            answer = subprocess.run(
                command, check=False, capture_output=True, text=True
            )
            if answer.returncode:
                sys.exit(answer.stderr)
    resources = json.loads(answer.stdout)["planned_values"]["root_module"]["resources"]
    return {
        r["index"]: r["values"]["inline_policy"]
        for r in resources
        if r["type"] == "aws_ssoadmin_permission_set_inline_policy"
    }


policies = planned_policies()
# The workloads account's number, from the only place the policies name it
account = re.search(r":(\d{12}):", policies["hdb-resale-infra"]).group(1)
ROLE = f"arn:aws:iam::{account}:role/hdb-resale-new"
CEILING = f"arn:aws:iam::{account}:policy/hdb-resale-boundary"
FUNCTION = f"arn:aws:lambda:ap-southeast-1:{account}:function:hdb-resale-demo"
IMAGES = f"arn:aws:ecr:ap-southeast-1:{account}:repository/hdb-resale-demo"
MLFLOW = f"arn:aws:sagemaker:ap-southeast-1:{account}:mlflow-app/app-1"
UNDER_CEILING = {"iam:PermissionsBoundary": CEILING}
OTHER_CEILING = {
    "iam:PermissionsBoundary": "arn:aws:iam::aws:policy/AdministratorAccess"
}

# What it means, the action, on what, in which context, and whether it must be allowed
CASES = {
    "hdb-resale-data-scientist": [
        ("fetch the data and models", "s3:GetObject", FILES, {}, True),
        ("log a run to MLflow", "sagemaker:CallMlflowAppApi", MLFLOW, {}, True),
        ("store a run's files", "s3:PutObject", RUNS, {}, True),
        ("open the demo", "lambda:InvokeFunctionUrl", FUNCTION, {}, True),
        ("put a model in the storage", "s3:PutObject", FILES, {}, False),
        ("delete a model", "s3:DeleteObject", FILES, {}, False),
        ("read Terraform's records", "s3:GetObject", STATE, {}, False),
        ("change the demo's code", "lambda:UpdateFunctionCode", FUNCTION, {}, False),
        ("create a role", "iam:CreateRole", ROLE, UNDER_CEILING, False),
        (
            "read another project's data",
            "s3:GetObject",
            f"{BUCKET}/other/files/x",
            {},
            False,
        ),
    ],
    "hdb-resale-infra": [
        ("update Terraform's records", "s3:PutObject", STATE, {}, True),
        ("release Terraform's lock", "s3:DeleteObject", f"{STATE}.tflock", {}, True),
        (
            "change the demo's memory",
            "lambda:UpdateFunctionConfiguration",
            FUNCTION,
            {},
            True,
        ),
        (
            "create a role under the ceiling",
            "iam:CreateRole",
            ROLE,
            UNDER_CEILING,
            True,
        ),
        ("give it rights", "iam:PutRolePolicy", ROLE, UNDER_CEILING, True),
        ("create a role without the ceiling", "iam:CreateRole", ROLE, {}, False),
        ("... or with another one", "iam:CreateRole", ROLE, OTHER_CEILING, False),
        (
            "give rights to a role without it",
            "iam:PutRolePolicy",
            ROLE,
            OTHER_CEILING,
            False,
        ),
        (
            "remove a role's ceiling",
            "iam:DeleteRolePermissionsBoundary",
            ROLE,
            UNDER_CEILING,
            False,
        ),
        ("change the ceiling", "iam:CreatePolicyVersion", CEILING, {}, False),
        (
            "create a user",
            "iam:CreateUser",
            f"arn:aws:iam::{account}:user/x",
            {},
            False,
        ),
        ("delete Terraform's records", "s3:DeleteObject", STATE, {}, False),
        ("put a model in the storage", "s3:PutObject", FILES, {}, False),
        ("upload an image", "ecr:PutImage", IMAGES, {}, False),
        ("change the demo's code", "lambda:UpdateFunctionCode", FUNCTION, {}, False),
    ],
}


def main() -> None:
    """Simulate every case, and exit 1 if one isn't as expected."""
    iam = boto3.client("iam")
    wrong = 0
    for group, cases in CASES.items():
        print(group)
        for meaning, action, resource, context, expected in cases:
            reply = iam.simulate_custom_policy(
                PolicyInputList=[policies[group]],
                ActionNames=[action],
                ResourceArns=[resource],
                ContextEntries=[
                    {
                        "ContextKeyName": key,
                        "ContextKeyValues": [value],
                        "ContextKeyType": "string",
                    }
                    for key, value in context.items()
                ],
            )
            allowed = reply["EvaluationResults"][0]["EvalDecision"] == "allowed"
            wrong += allowed != expected
            mark = "ok   " if allowed == expected else "WRONG"
            print(f"  {mark} {'can   ' if allowed else 'cannot'} {meaning}")
    if wrong:
        sys.exit(f"{wrong} right(s) not as expected")


if __name__ == "__main__":
    main()
