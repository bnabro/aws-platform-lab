"""Tests for apps/setup.py.

The first half runs the setup against a real Postgres started for the test, through a stand-in
for the Data API, so the SQL, the hashed passwords and the logins are all real. Its admin is
not a superuser, just able to create databases and roles, much like Aurora's.

The second half uses a pretend AWS whose every call is checked against AWS's own published
API description, for the paths a real database can't easily show: waking from a pause,
bad tags, and logins that fail.
"""
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

import botocore.session
import pytest
from botocore.validate import validate_parameters
from setup import Setup, SetupFailed, main, scram

SESSION = botocore.session.get_session()
ADMIN_SECRET, APP_SECRET, OTHER_SECRET = "arn:secret:admin", "arn:secret:brain-on-gain", "arn:secret:other"


def checked(service, operation, args):
    validate_parameters(args, SESSION.get_service_model(service).operation_model(operation).input_shape)


class Secrets:
    """Secrets Manager, in memory."""

    def __init__(self, apps):
        self.apps, self.values, self.puts = apps, {}, 0
        self.exceptions = SESSION.create_client("secretsmanager", region_name="us-east-2", aws_access_key_id="x", aws_secret_access_key="x").exceptions

    def list_secrets(self, **a):
        checked("secretsmanager", "ListSecrets", a)
        return {"SecretList": [{"ARN": arn, "Name": f"platform-dev/apps/{app}/database",
                                "Tags": [{"Key": "PlatformApp", "Value": "true"}, {"Key": "App", "Value": app}, {"Key": "Database", "Value": db}]}
                               for arn, (app, db) in self.apps.items()]}

    def get_secret_value(self, **a):
        checked("secretsmanager", "GetSecretValue", a)
        if a["SecretId"] not in self.values:
            raise self.exceptions.ResourceNotFoundException({"Error": {"Code": "ResourceNotFoundException"}}, "GetSecretValue")
        return {"SecretString": self.values[a["SecretId"]]}

    def put_secret_value(self, **a):
        checked("secretsmanager", "PutSecretValue", a)
        self.values[a["SecretId"]], self.puts = a["SecretString"], self.puts + 1


class RDS:
    def describe_db_clusters(self, **a):
        checked("rds", "DescribeDBClusters", a)
        return {"DBClusters": [{"DBClusterArn": "arn:rds:cluster", "DatabaseName": "app", "MasterUserSecret": {"SecretArn": ADMIN_SECRET}}]}


# --- a real Postgres --------------------------------------------------------------------

def postgres_bin():
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    versions = sorted(Path("/usr/lib/postgresql").glob("*/bin/initdb"))
    return versions[-1].parent if versions else None


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    bin_dir = postgres_bin()
    if os.geteuid() == 0:
        pytest.skip("Postgres won't run as root; run the tests as an ordinary user")
    if not bin_dir:
        if os.environ.get("CI"):
            pytest.fail("Postgres isn't installed")
        pytest.skip("needs Postgres installed (initdb, pg_ctl)")
    folder = tmp_path_factory.mktemp("pg")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    subprocess.run([bin_dir / "initdb", "-D", folder / "data", "-U", "root", "--auth-local=trust", "--auth-host=scram-sha-256"],
                   check=True, capture_output=True)
    subprocess.run([bin_dir / "pg_ctl", "-D", folder / "data", "-o", f"-p {port} -k {folder} -c listen_addresses=127.0.0.1",
                    "-l", folder / "log", "-w", "start"], check=True, capture_output=True)
    import psycopg
    with psycopg.connect(host=str(folder), port=port, user="root", dbname="postgres", autocommit=True) as c:
        # Like Aurora's admin: can make databases and roles, but is not a superuser.
        c.execute("create role admin with login createdb createrole password 'adminpw'")
        c.execute("create database app owner admin")
        c.execute("create role other with login password 'otherpw'")
    yield port
    subprocess.run([bin_dir / "pg_ctl", "-D", folder / "data", "-m", "immediate", "stop"], capture_output=True)


class DataAPI:
    """Turns Data API calls into real Postgres logins and queries."""

    def __init__(self, port, secrets):
        self.port, self.secrets, self.statements = port, secrets, []

    def login(self, arn):
        if arn == ADMIN_SECRET:
            return "admin", "adminpw"
        if arn == OTHER_SECRET:
            return "other", "otherpw"
        stored = json.loads(self.secrets.values[arn])
        return stored["username"], stored["password"]

    def execute_statement(self, **a):
        checked("rds-data", "ExecuteStatement", a)
        import psycopg
        self.statements.append(a["sql"])
        user, password = self.login(a["secretArn"])
        values = {p["name"]: p["value"]["stringValue"] for p in a.get("parameters", [])}
        with psycopg.connect(host="127.0.0.1", port=self.port, user=user, password=password, dbname=a["database"], autocommit=True) as c:
            cur = c.execute(re.sub(r":(\w+)", r"%(\1)s", a["sql"]), values)
            rows = cur.fetchall() if cur.description else []
        return {"records": [[{"stringValue": str(v)} for v in row] for row in rows]}


@pytest.fixture
def real(server):
    secrets = Secrets({APP_SECRET: ("brain-on-gain", "brainongain")})
    data = DataAPI(server, secrets)
    yield Setup(RDS(), data, secrets, "brain-on-gain-dev", log=lambda *_: None), secrets, data
    # leave the server clean for the next test
    data.execute_statement(resourceArn="arn:rds:cluster", secretArn=ADMIN_SECRET, database="app", sql='drop database if exists "brainongain"')
    data.execute_statement(resourceArn="arn:rds:cluster", secretArn=ADMIN_SECRET, database="app", sql='drop role if exists "brainongain"')


def ask(data, secret, database, sql):
    return [[cell["stringValue"] for cell in row] for row in data.execute_statement(resourceArn="arn:rds:cluster", secretArn=secret, database=database, sql=sql)["records"]]


def test_creates_a_database_the_app_owns_and_can_log_in_to(real):
    setup, secrets, data = real
    assert setup.run() == ["brain-on-gain"]
    stored = json.loads(secrets.values[APP_SECRET])
    assert stored["username"] == "brainongain" and stored["dbname"] == "brainongain" and len(stored["password"]) == 40
    assert ask(data, APP_SECRET, "brainongain", "select current_user") == [["brainongain"]]
    ask(data, APP_SECRET, "brainongain", "create table designs (id int)")  # it owns the place
    assert ask(data, ADMIN_SECRET, "app", "select pg_get_userbyid(datdba) from pg_database where datname = 'brainongain'") == [["brainongain"]]


def test_the_password_never_appears_in_sql(real):
    setup, secrets, data = real
    setup.run()
    password = json.loads(secrets.values[APP_SECRET])["password"]
    assert not any(password in s for s in data.statements)
    assert any("SCRAM-SHA-256$4096:" in s for s in data.statements)


def test_other_logins_cannot_even_connect(real):
    setup, _, data = real
    setup.run()
    import psycopg
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        ask(data, OTHER_SECRET, "brainongain", "select 1")


def test_running_again_changes_nothing(real):
    setup, secrets, data = real
    setup.run()
    before = secrets.values[APP_SECRET]
    setup.run()
    assert secrets.values[APP_SECRET] == before and secrets.puts == 1
    assert ask(data, APP_SECRET, "brainongain", "select current_user") == [["brainongain"]]


def test_rotating_gives_a_new_password_that_works(real):
    setup, secrets, data = real
    setup.run()
    old = json.loads(secrets.values[APP_SECRET])["password"]
    setup.run(rotate=["brain-on-gain"])
    assert json.loads(secrets.values[APP_SECRET])["password"] != old
    assert ask(data, APP_SECRET, "brainongain", "select current_user") == [["brainongain"]]


def test_a_secret_restored_from_elsewhere_is_made_to_work(real):
    setup, secrets, data = real
    setup.run()
    secrets.values[APP_SECRET] = json.dumps({"engine": "postgres", "username": "brainongain", "password": "restoredByHand1", "dbname": "brainongain"})
    setup.run()
    assert ask(data, APP_SECRET, "brainongain", "select current_user") == [["brainongain"]]


def test_a_new_secret_for_an_existing_role_resets_the_role(real):
    setup, secrets, data = real
    setup.run()
    del secrets.values[APP_SECRET]  # say the secret was deleted and made again by Terraform
    setup.run()
    assert ask(data, APP_SECRET, "brainongain", "select current_user") == [["brainongain"]]


# --- a pretend AWS ----------------------------------------------------------------------

class FakeData:
    """Answers the setup's own questions, and can pretend to be asleep or to refuse a login."""

    class DatabaseResumingException(Exception):
        pass

    def __init__(self, asleep=0, refuse=False):
        self.asleep, self.refuse, self.statements = asleep, refuse, []

    def execute_statement(self, **a):
        checked("rds-data", "ExecuteStatement", a)
        if self.asleep:
            self.asleep -= 1
            raise self.DatabaseResumingException("The Aurora DB instance is resuming after being auto-paused")
        self.statements.append(a["sql"])
        if a["sql"] == "select current_user":
            if self.refuse:
                raise RuntimeError("password authentication failed")
            return {"records": [[{"stringValue": a["database"]}]]}
        return {"records": []}


def fake(apps=None, **data):
    secrets = Secrets(apps or {APP_SECRET: ("brain-on-gain", "brainongain")})
    slept, said = [], []
    setup = Setup(RDS(), FakeData(**data), secrets, "brain-on-gain-dev", sleep=slept.append, log=said.append, password=lambda: "x" * 40)
    return setup, slept, said


def test_waits_for_a_paused_database_to_wake():
    setup, slept, said = fake(asleep=3)
    setup.run()
    assert slept == [10, 10, 10] and "The database is waking up" in said


def test_nothing_after_a_colon_could_look_like_a_parameter():
    for _ in range(20):
        verifier = scram("somePassword123")
        assert not re.search(r":[A-Za-z0-9_]", verifier), verifier


def test_a_bad_database_tag_stops_before_any_sql():
    setup, _, _ = fake(apps={APP_SECRET: ("brain-on-gain", 'x"; drop database app; --')})
    with pytest.raises(SetupFailed, match="isn't a safe Postgres name"):
        setup.run()
    assert setup.data.statements == []


def test_says_what_to_do_when_the_app_cannot_log_in():
    setup, _, _ = fake(refuse=True)
    with pytest.raises(SetupFailed, match="Run again with --rotate brain-on-gain"):
        setup.run()


def test_rotating_an_unknown_app_is_refused():
    setup, _, _ = fake()
    with pytest.raises(SetupFailed, match="no such app"):
        setup.run(rotate=["nope"])


def test_scram_matches_the_published_example():
    """RFC 7677's worked exchange: password "pencil". The server's signature it publishes can only
    come out right if the stored server key is right."""
    import base64
    import hmac
    verifier = scram("pencil", base64.b64decode("W22ZaJ0SNY7soEsUEjb6gQ=="))
    server_key = base64.b64decode(verifier.split("$")[2].split(":")[1])
    auth = ("n=user,r=rOprNGfwEbeRWgbNEkqO,"
            "r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096,"
            "c=biws,r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0")
    signature = base64.b64encode(hmac.new(server_key, auth.encode(), "sha256").digest()).decode()
    assert signature == "6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4="


def test_command_line_reports_failure_as_an_error(monkeypatch, capsys):
    class Boom(Setup):
        def run(self, rotate=()):
            raise SetupFailed("it broke")
    monkeypatch.setattr("setup.Setup", Boom)
    import boto3
    monkeypatch.setattr(boto3, "client", lambda *a, **k: None)
    assert main(["c"]) == 1 and "::error::it broke" in capsys.readouterr().out
