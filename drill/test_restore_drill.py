"""Runs the whole drill against a pretend AWS, including the ways it can go wrong.

Every call is checked against AWS's own published API description, so a
misspelled or missing parameter fails here instead of at 2 a.m.
"""
from datetime import datetime, timedelta, timezone
import botocore.session
import pytest
from botocore.validate import validate_parameters
from restore_drill import MARKER, Drill, DrillFailed, report

SESSION = botocore.session.get_session()
SOURCE = "shop"


class FakeAWS:
    """Just enough of RDS and its Data API to restore a database. Time only moves when someone sleeps."""

    def __init__(self):
        self.clock = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
        self.clusters, self.instances, self.calls, self.asleep = {}, {}, [], 2
        self.add_cluster(SOURCE, {"public.users": ["ada"], "public.designs": ["fuzz", "boost"], "public.empty": []})
        self.backups_stuck = self.lose_table = self.lose_rows = self.lose_marker = self.instance_never_ready = False
        self.slow_sql_access = 3  # AWS says SQL access is on before it really is
        client = SESSION.create_client("rds", region_name="us-east-2", aws_access_key_id="x", aws_secret_access_key="x")
        self.exceptions = client.exceptions

    def add_cluster(self, name, tables, created=None):
        self.clusters[name] = {"tables": {k: list(v) for k, v in tables.items()}, "created": created or self.clock, "status": "available",
                               "secret": name == SOURCE, "http": name == SOURCE}

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def check(self, service, operation, args):
        self.calls.append(operation)
        validate_parameters(args, SESSION.get_service_model(service).operation_model(operation).input_shape)

    def missing(self, kind="DBClusterNotFoundFault"):
        return getattr(self.exceptions, kind)({"Error": {"Code": kind}}, "x")

    # --- rds ---
    def describe_db_clusters(self, **a):
        self.check("rds", "DescribeDBClusters", a)
        names = [a["DBClusterIdentifier"]] if a else list(self.clusters)
        if any(n not in self.clusters for n in names):
            raise self.missing()
        out = []
        for n in names:
            c = self.clusters[n]
            item = dict(DBClusterIdentifier=n, DBClusterArn=f"arn:aws:rds:{n}", Status=c["status"], Engine="aurora-postgresql", DBSubnetGroup="data",
                        DBClusterParameterGroup="pg17", VpcSecurityGroups=[{"VpcSecurityGroupId": "sg-1"}], ClusterCreateTime=c["created"],
                        LatestRestorableTime=self.clock - timedelta(hours=1 if self.backups_stuck else 0, minutes=4), HttpEndpointEnabled=c["http"],
                        DBClusterMembers=[{"DBInstanceIdentifier": i} for i, owner in self.instances.items() if owner == n])
            if c["secret"]:
                item["MasterUserSecret"] = {"SecretArn": f"arn:aws:secret:{n}", "SecretStatus": "active"}
            out.append(item)
        return {"DBClusters": out}

    def get_paginator(self, _):
        return type("Pages", (), {"paginate": lambda _: [self.describe_db_clusters()]})()

    def restore_db_cluster_to_point_in_time(self, **a):
        self.check("rds", "RestoreDBClusterToPointInTime", a)
        assert a["RestoreType"] == "full-copy"
        tables = {k: list(v) for k, v in self.clusters[a["SourceDBClusterIdentifier"]]["tables"].items()}
        if self.lose_table:
            del tables["public.users"]
        if self.lose_rows:
            tables["public.designs"] = []
        if self.lose_marker:
            tables[MARKER] = ["something older"]
        self.add_cluster(a["DBClusterIdentifier"], tables)

    def modify_db_cluster(self, **a):
        self.check("rds", "ModifyDBCluster", a)
        assert a["DBClusterIdentifier"] != SOURCE, "the drill must never modify the real database"
        self.clusters[a["DBClusterIdentifier"]]["secret"] = True

    def enable_http_endpoint(self, **a):
        self.check("rds", "EnableHttpEndpoint", a)
        self.clusters[a["ResourceArn"].removeprefix("arn:aws:rds:")]["http"] = True

    def create_db_instance(self, **a):
        self.check("rds", "CreateDBInstance", a)
        self.instances[a["DBInstanceIdentifier"]] = a["DBClusterIdentifier"]

    def describe_db_instances(self, **a):
        self.check("rds", "DescribeDBInstances", a)
        return {"DBInstances": [{"DBInstanceStatus": "creating" if self.instance_never_ready else "available"}]}

    def delete_db_instance(self, **a):
        self.check("rds", "DeleteDBInstance", a)
        del self.instances[a["DBInstanceIdentifier"]]

    def delete_db_cluster(self, **a):
        self.check("rds", "DeleteDBCluster", a)
        assert a["DBClusterIdentifier"] != SOURCE, "the drill must never delete the real database"
        del self.clusters[a["DBClusterIdentifier"]]

    # --- rds-data ---
    def execute_statement(self, **a):
        self.check("rds-data", "ExecuteStatement", a)
        name = a["resourceArn"].removeprefix("arn:aws:rds:")
        assert a["secretArn"] == f"arn:aws:secret:{name}", "each cluster must be opened with its own password"
        if self.asleep:
            self.asleep -= 1
            raise type("DatabaseResumingException", (Exception,), {})("waking up")
        if name != SOURCE and self.slow_sql_access:
            self.slow_sql_access -= 1
            raise type("HttpEndpointNotEnabledException", (Exception,), {})("HttpEndpoint is being enabled")
        tables, sql = self.clusters[name]["tables"], a["sql"]
        value = a["parameters"][0]["value"]["stringValue"] if a["parameters"] else None
        rows = []
        if sql.startswith("create table"):
            tables.setdefault(MARKER, [])
        elif sql.startswith("insert"):
            tables[MARKER].append(value)
        elif sql.startswith("select count"):
            rows = [len(tables[sql.split("from ")[1]])]
        elif sql.startswith("select id"):
            rows = [r for r in tables[MARKER] if r == value]
        elif "information_schema.tables" in sql:
            rows = sorted(tables)
        return {"records": [[{"longValue" if isinstance(r, int) else "stringValue": r}] for r in rows]}


@pytest.fixture
def aws():
    return FakeAWS()


def drill(aws):
    return Drill(aws, aws, SOURCE, sleep=aws.sleep, now=aws.now, log=lambda _: None)


def assert_only_the_real_database_remains(aws):
    assert list(aws.clusters) == [SOURCE] and not aws.instances


def test_a_good_backup_passes_and_cleans_up(aws):
    result = drill(aws).run()
    assert result["tables"] == 4 and result["backup_lag_seconds"] >= 240
    assert_only_the_real_database_remains(aws)


@pytest.mark.parametrize("problem,message", [
    ("lose_marker", "marker row is missing"),
    ("lose_table", "public.users"),
    ("lose_rows", "public.designs"),
    ("instance_never_ready", "gave up waiting"),
])
def test_a_bad_restore_fails_and_still_cleans_up(aws, problem, message):
    setattr(aws, problem, True)
    with pytest.raises(DrillFailed, match=message):
        drill(aws).run()
    assert_only_the_real_database_remains(aws)


def test_gives_up_and_says_why_if_sql_access_never_arrives(aws):
    aws.slow_sql_access = 10_000
    with pytest.raises(DrillFailed, match="HttpEndpoint is being enabled"):
        drill(aws).run()
    assert_only_the_real_database_remains(aws)


def test_backups_that_stopped_are_noticed_before_restoring(aws):
    aws.backups_stuck = True
    with pytest.raises(DrillFailed, match="backup to catch up"):
        drill(aws).run()
    assert "RestoreDBClusterToPointInTime" not in aws.calls


def test_copies_left_by_a_killed_drill_are_removed(aws):
    aws.add_cluster(f"{SOURCE}-drill-20260101000000", {}, created=aws.clock - timedelta(days=4))
    drill(aws).run()
    assert_only_the_real_database_remains(aws)


def test_refuses_to_delete_anything_but_a_drill_copy(aws):
    with pytest.raises(ValueError, match="refusing"):
        drill(aws).remove(SOURCE)
    assert SOURCE in aws.clusters


@pytest.mark.parametrize("result,names", [
    ({"restore_seconds": 600, "backup_lag_seconds": 240, "tables": 4}, ["Success", "RestoreTime", "BackupLag"]),
    (None, ["Success"]),
])
def test_results_reach_cloudwatch(result, names):
    class CloudWatch:
        def put_metric_data(self, **a):
            validate_parameters(a, SESSION.get_service_model("cloudwatch").operation_model("PutMetricData").input_shape)
            self.data = a["MetricData"]
    cloudwatch = CloudWatch()
    report(cloudwatch, SOURCE, result)
    assert [m["MetricName"] for m in cloudwatch.data] == names
    assert cloudwatch.data[0]["Value"] == (1 if result else 0)
