"""Give each app its own database and login on the shared cluster.

For every secret tagged PlatformApp=true (made by modules/app-database):

1. Create the app's database, if it isn't there yet.
2. Create its login role, if it isn't there yet, and make it the database's owner.
3. Make sure the secret holds that role's password. A new password is made only when the
   role or the secret is new, or when asked to rotate.
4. Prove the app can log in with what's in the secret, by running a query as the app.

Safe to run again and again: each step checks before it changes anything.

Usage: python setup.py <cluster-id> [--rotate APP]
"""
import argparse
import base64
import hashlib
import hmac
import json
import re
import secrets
import string
import sys
import time

NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")  # the same rule as modules/app-database
ALPHABET = string.ascii_letters + string.digits  # no quotes or backslashes, so it is safe inside SQL


class SetupFailed(Exception):
    pass


def new_password():
    return "".join(secrets.choice(ALPHABET) for _ in range(40))


def scram(password, salt=None, iterations=4096):
    """The SCRAM-SHA-256 form Postgres stores for a password (RFC 7677).

    Postgres accepts this in place of the password itself, so the real password never appears
    in SQL, where a slow-statement log could catch it.

    The Data API marks parameters as :name, and this text has two colons. So that no parser
    could ever mistake what follows a colon for a parameter name, the salt is picked to start
    with "+", and salts are tried until the server key starts with "+" or "/" (about 32 tries).
    """
    b64 = lambda b: base64.b64encode(b).decode()
    while True:
        given = salt or bytes([0xF8 | secrets.randbelow(4)]) + secrets.token_bytes(15)  # 111110xx: base64 "+"
        salted = hashlib.pbkdf2_hmac("sha256", password.encode(), given, iterations)
        stored = hashlib.sha256(hmac.new(salted, b"Client Key", "sha256").digest()).digest()
        server = hmac.new(salted, b"Server Key", "sha256").digest()
        if salt or b64(server)[0] in "+/":
            return f"SCRAM-SHA-256${iterations}:{b64(given)}${b64(stored)}:{b64(server)}"


class Setup:
    def __init__(self, rds, data, secrets_client, cluster_id, sleep=time.sleep, log=print, password=new_password):
        self.rds, self.data, self.secrets, self.cluster_id = rds, data, secrets_client, cluster_id
        self.sleep, self.log, self.password = sleep, log, password

    # --- helpers ----------------------------------------------------------

    def sql(self, secret_arn, database, statement, **values):
        """Run SQL over HTTPS. A paused database wakes when asked; keep asking for up to five minutes."""
        for attempt in range(30):
            try:
                reply = self.data.execute_statement(
                    resourceArn=self.cluster["DBClusterArn"], secretArn=secret_arn, database=database, sql=statement,
                    parameters=[{"name": k, "value": {"stringValue": v}} for k, v in values.items()])
                return [[next(iter(cell.values())) for cell in row] for row in reply.get("records", [])]
            except Exception as error:
                if "DatabaseResuming" not in type(error).__name__ or attempt == 29:
                    raise
                if attempt == 0:
                    self.log("The database is waking up")
                self.sleep(10)

    def admin(self, statement, **values):
        return self.sql(self.cluster["MasterUserSecret"]["SecretArn"], self.cluster["DatabaseName"], statement, **values)

    def apps(self):
        """Every app secret on this platform, found by its tags."""
        found, token = [], None
        while True:
            page = self.secrets.list_secrets(Filters=[{"Key": "tag-key", "Values": ["PlatformApp"]}], **({"NextToken": token} if token else {}))
            for s in page["SecretList"]:
                tags = {t["Key"]: t["Value"] for t in s.get("Tags", [])}
                if tags.get("PlatformApp") == "true":
                    if not NAME.match(tags.get("Database", "")):
                        raise SetupFailed(f"{s['Name']}: its Database tag {tags.get('Database')!r} isn't a safe Postgres name")
                    found.append({"app": tags.get("App", s["Name"]), "database": tags["Database"], "secret": s["ARN"]})
            token = page.get("NextToken")
            if not token:
                return sorted(found, key=lambda a: a["app"])

    def stored_password(self, secret_arn):
        try:
            return json.loads(self.secrets.get_secret_value(SecretId=secret_arn)["SecretString"])["password"]
        except self.secrets.exceptions.ResourceNotFoundException:
            return None  # the secret exists but has never been given a value

    # --- the setup --------------------------------------------------------

    def run(self, rotate=()):
        self.cluster = self.rds.describe_db_clusters(DBClusterIdentifier=self.cluster_id)["DBClusters"][0]
        apps = self.apps()
        if not apps:
            self.log("No apps to set up")
        unknown = set(rotate) - {a["app"] for a in apps}
        if unknown:
            raise SetupFailed(f"asked to rotate {', '.join(sorted(unknown))}, but there is no such app")
        for app in apps:
            self.set_up(app, app["app"] in rotate)
        return [a["app"] for a in apps]

    def set_up(self, app, rotate):
        name, secret = app["database"], app["secret"]
        self.log(f"{app['app']}: database {name}")

        if not self.admin("select 1 from pg_database where datname = :name", name=name):
            self.admin(f'create database "{name}"')
            self.log("  created the database")

        role_exists = bool(self.admin("select 1 from pg_roles where rolname = :name", name=name))
        password = self.stored_password(secret)
        if rotate or password is None or not role_exists:
            password = self.password()
            # Store it first. If setting it on the role then fails, the next run fixes the role.
            self.secrets.put_secret_value(SecretId=secret, SecretString=json.dumps(
                {"engine": "postgres", "username": name, "password": password, "dbname": name}))
            if role_exists:
                self.admin(f"alter role \"{name}\" with login password '{scram(password)}'")
                self.log("  set a new password")
            else:
                self.admin(f"create role \"{name}\" with login password '{scram(password)}'")
                self.log("  created the login role")
        else:
            # The secret may have been restored or edited by hand; make the role agree with it.
            self.admin(f"alter role \"{name}\" with login password '{scram(password)}'")

        self.admin(f'revoke all on database "{name}" from public')  # other apps can't even connect
        # Aurora's admin isn't a true superuser: since Postgres 16 it can only hand a database to a
        # role it can act as. It created the role, so it may grant itself that.
        self.admin(f'grant "{name}" to current_user')
        self.admin(f'alter database "{name}" owner to "{name}"')

        # The proof: log in as the app, with what's in the secret, and ask who we are.
        try:
            who = self.sql(secret, name, "select current_user")
        except Exception as error:
            raise SetupFailed(f"{app['app']} can't log in with its secret ({error}). Run again with --rotate {app['app']}") from None
        if who != [[name]]:
            raise SetupFailed(f"{app['app']} logged in as {who}, not {name}")
        self.log(f"  {app['app']} can log in")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cluster_id")
    parser.add_argument("--rotate", action="append", default=[], metavar="APP", help="give this app a new password")
    args = parser.parse_args(argv)

    import boto3
    try:
        Setup(boto3.client("rds"), boto3.client("rds-data"), boto3.client("secretsmanager"), args.cluster_id).run(args.rotate)
    except SetupFailed as failure:
        print(f"::error::{failure}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
