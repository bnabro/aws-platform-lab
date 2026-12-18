# AWS platform lab

The shared cloud foundation for my projects: a private network, a Postgres database,
and an automated drill that proves the database can be recovered.

| Folder | Holds |
|---|---|
| `modules/network` | A network across 2 or 3 zones, in three layers: public, private and data. The data layer has no route to the internet |
| `modules/postgres` | Aurora Postgres: encrypted, private, password managed by AWS, pauses when idle |
| `modules/app-database` | An app's own database on the shared cluster: the secret for its login |
| `apps/` | Creates each app's database and login role, and proves the app can log in |
| `live/dev` | The dev environment, built from those modules |
| `drill/` | The restore drill |
| `docs/decisions/` | Why things are the way they are |
| `terraform/`, `ansible/`, `k8s/` | Earlier lab work: a load-balanced, auto-scaling web tier, configured with Ansible, and Kubernetes manifests |

## The restore drill

Twice a week, a GitHub workflow:

1. writes a marker row to the database,
2. waits until the backup covers it,
3. restores that backup into a separate cluster,
4. checks the marker and every table,
5. records the time taken, then deletes the copy.

If no drill passes for seven days, an alarm emails me. That includes drills that never ran.
The first passing drill restored and checked the database in 11.1 minutes.

## App databases

Apps share the cluster but each gets its own database and login, and never sees the admin
password ([why](docs/decisions/004-app-databases.md)). To add one:

1. Add it to `local.apps` in `live/dev/apps.tf` and apply.
2. Run **App databases** from the Actions tab. It creates the database and role, stores the
   password in `platform-dev/apps/<app>/database`, and checks the app can log in.

The app finds the cluster and that secret by name, and talks to its database through the
Data API. To give an app a new password, run the workflow with its name in **rotate**.

## Plans on pull requests

A pull request that touches `live/` or `modules/` gets a comment showing exactly what it
would change in AWS. The role behind it can read but not change anything, and is blocked
from secrets and from every S3 bucket except the Terraform state. Applying stays manual.

## Test it

None of this needs an AWS account.

    (cd modules/network && terraform init && terraform test)
    (cd modules/postgres && terraform init && terraform test)
    (cd drill && pip install -r requirements.txt && python3 -m pytest -q)
    (cd apps && pip install -r requirements.txt && python3 -m pytest -q)   # starts a real Postgres if one is installed

## Run the dev environment

1. Create `live/dev/terraform.tfvars` (ignored by git):

       github_owner_id = "..."
       github_repo_id  = "..."
       alert_email     = "..."

   `gh api repos/noahafenton/aws-platform-lab --jq '.owner.id, .id'` prints the two IDs.
2. `cd live/dev && terraform init && terraform plan -out=tfplan && terraform apply tfplan`
3. Confirm the alarm subscription from the email AWS sends.
4. Add the `DRILL_ROLE_ARN`, `DRILL_CLUSTER`, `PLAN_ROLE_ARN` and `APP_SETUP_ROLE_ARN` outputs as
   GitHub Actions variables, and the alert email as the secret `ALERT_EMAIL`.
5. Run **Restore drill** from the Actions tab.

To stop paying for it: `terraform destroy`.
