# 4. Each app gets its own database and login

**Decision:** apps share one Aurora cluster, but each gets its own database, owned by its own
login role, with the password in a secret only that app can read. The platform creates them;
apps never see the admin login.

**How it's split**
- **Terraform** (`modules/app-database`) makes the app's secret, empty, named
  `platform-dev/apps/<app>/database` and tagged with the app's database name.
- **`apps/setup.py`**, run by the "App databases" workflow, creates the database and role,
  writes the password into the secret, and proves the app can log in with it.
- **Apps** find the cluster and their secret by name, and connect through the Data API.
  Their own schema is theirs to manage.

**Why**
- **One app can't read another's data**, or take the platform down with a bad migration.
  `revoke all on database ... from public` means other logins can't even connect.
- **The password never enters Terraform state.** Terraform only makes an empty secret; the
  script generates the password and stores it straight into Secrets Manager.
- **The password never appears in SQL either.** Postgres is given the SCRAM-SHA-256 hash, so
  even a slow-statement log entry would show nothing usable.
- **Apps find things by name, not by copied outputs.** The pull-request plan role is blocked
  from reading SSM parameters, and Secrets Manager names and tags are readable metadata.

**Choices**
- **A script for the SQL, not a Terraform Postgres provider.** That provider needs a network
  path to the database, which has none on purpose. The Data API needs only AWS permissions.
- **Safe to re-run.** It checks before each change, and if a secret was restored or edited by
  hand, it makes the role match the secret.

**Limits and next steps**
- The restore drill checks the tables of the `app` database only. The backup covers every
  database in the cluster, but the drill should also count each app's tables.
- Password rotation is manual (`--rotate APP`). Automatic rotation would need a rotation Lambda
  inside the network.
