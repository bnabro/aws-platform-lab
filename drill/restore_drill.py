"""Prove the database backups work by using one.

1. Write a marker row to the real database.
2. Wait until AWS says the backup covers that moment.
3. Restore the backup into a brand-new, separate cluster.
4. Check that the marker and every table made it across.
5. Record how long it took, then delete the copy, whatever happened.

Usage: python restore_drill.py <cluster-id> [--database app]
"""
import argparse
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

MARKER = "restore_drill.marker"
TABLES = """
    select quote_ident(table_schema) || '.' || quote_ident(table_name)
    from information_schema.tables
    where table_type = 'BASE TABLE' and table_schema not in ('pg_catalog', 'information_schema')
    order by 1"""


class DrillFailed(Exception):
    pass


class Drill:
    def __init__(self, rds, data, cluster_id, database="app", sleep=time.sleep, now=lambda: datetime.now(timezone.utc), log=print):
        self.rds, self.data, self.source_id, self.database = rds, data, cluster_id, database
        self.sleep, self.now, self.log = sleep, now, log
        self.prefix = f"{cluster_id}-drill-"
        self.copy_id = self.prefix + now().strftime("%Y%m%d%H%M%S")

    # --- small helpers ----------------------------------------------------

    def cluster(self, name):
        return self.rds.describe_db_clusters(DBClusterIdentifier=name)["DBClusters"][0]

    def wait(self, what, ready, minutes, every=15):
        deadline = self.now() + timedelta(minutes=minutes)
        while True:
            result = ready()
            if result:
                return result
            if self.now() >= deadline:
                raise DrillFailed(f"gave up waiting {minutes} minutes for {what}")
            self.sleep(every)

    def sql(self, cluster, statement, **values):
        """Run SQL over HTTPS, trying again if the database says it is waking up or still being set up.

        AWS can report SQL access as enabled on a new cluster minutes before it works,
        so the only answer worth trusting is a query that succeeds.
        """
        reason = "no answer yet"

        def attempt():
            nonlocal reason
            try:
                return self.data.execute_statement(
                    resourceArn=cluster["DBClusterArn"], secretArn=cluster["MasterUserSecret"]["SecretArn"],
                    database=self.database, sql=statement,
                    parameters=[{"name": k, "value": {"stringValue": v}} for k, v in values.items()])
            except Exception as error:
                if not any(name in type(error).__name__ for name in ("DatabaseResuming", "HttpEndpointNotEnabled")):
                    raise
                reason = str(error)
                return None
        try:
            rows = self.wait("the database to answer", attempt, minutes=10, every=10).get("records", [])
        except DrillFailed as failure:
            raise DrillFailed(f"{failure}. Last reply: {reason}") from None
        return [next(iter(row[0].values())) for row in rows]

    def count_rows(self, cluster):
        return {table: self.sql(cluster, f"select count(*) from {table}")[0] for table in self.sql(cluster, TABLES)}

    # --- the drill --------------------------------------------------------

    def run(self):
        self.remove_leftovers()
        source = self.cluster(self.source_id)
        marker = str(uuid.uuid4())

        self.log(f"Writing marker {marker} to {self.source_id}")
        self.sql(source, "create schema if not exists restore_drill")
        self.sql(source, f"create table if not exists {MARKER} (id text primary key, written_at timestamptz not null default now())")
        before = self.count_rows(source)
        self.sql(source, f"insert into {MARKER} (id) values (:id)", id=marker)
        written = self.now()

        self.log("Waiting for the backup to cover it")
        self.wait("the backup to catch up", lambda: self.cluster(self.source_id)["LatestRestorableTime"] > written, minutes=30)
        backup_lag = self.now() - written

        started = self.now()
        try:
            copy = self.restore(source)
            self.verify(copy, marker, before)
            took = self.now() - started
        finally:
            self.remove(self.copy_id)
        return {"restore_seconds": took.total_seconds(), "backup_lag_seconds": backup_lag.total_seconds(), "tables": len(before)}

    def restore(self, source):
        self.log(f"Restoring into {self.copy_id}")
        self.rds.restore_db_cluster_to_point_in_time(
            SourceDBClusterIdentifier=self.source_id, DBClusterIdentifier=self.copy_id, UseLatestRestorableTime=True,
            # A copy-on-write clone would be quicker, but it shares storage with the original,
            # so it would say nothing about the backup.
            RestoreType="full-copy",
            DBSubnetGroupName=source["DBSubnetGroup"], DBClusterParameterGroupName=source["DBClusterParameterGroup"],
            VpcSecurityGroupIds=[g["VpcSecurityGroupId"] for g in source["VpcSecurityGroups"]],
            ServerlessV2ScalingConfiguration={"MinCapacity": 0.5, "MaxCapacity": 2},
            DeletionProtection=False, Tags=[{"Key": "Purpose", "Value": "restore-drill"}])
        self.wait("the restored cluster", lambda: self.cluster(self.copy_id)["Status"] == "available", minutes=60)

        # The copy gets its own password, so checking it never relies on the original.
        self.rds.modify_db_cluster(DBClusterIdentifier=self.copy_id, ManageMasterUserPassword=True, ApplyImmediately=True)
        self.rds.create_db_instance(DBInstanceIdentifier=f"{self.copy_id}-1", DBClusterIdentifier=self.copy_id,
                                    Engine=source["Engine"], DBInstanceClass="db.serverless", PubliclyAccessible=False)
        self.wait("the restored instance", lambda: self.rds.describe_db_instances(DBInstanceIdentifier=f"{self.copy_id}-1")
                  ["DBInstances"][0]["DBInstanceStatus"] == "available", minutes=30)

        def ready():
            copy = self.cluster(self.copy_id)
            active = copy.get("MasterUserSecret", {}).get("SecretStatus") == "active"
            return copy if copy["Status"] == "available" and active else None
        copy = self.wait("the restored cluster's password", ready, minutes=15)
        self.rds.enable_http_endpoint(ResourceArn=copy["DBClusterArn"])
        return self.wait("SQL access to the restored cluster",
                         lambda: (c := self.cluster(self.copy_id)).get("HttpEndpointEnabled") and c, minutes=10)

    def verify(self, copy, marker, before):
        self.log("Checking the restored data")
        if self.sql(copy, f"select id from {MARKER} where id = :id", id=marker) != [marker]:
            raise DrillFailed("the marker row is missing from the restored database")
        after = self.count_rows(copy)
        missing = sorted(set(before) - set(after))
        emptied = sorted(t for t in before if before[t] and not after.get(t) and t not in missing)
        if missing or emptied:
            raise DrillFailed(f"restored data is incomplete. Missing tables: {missing or 'none'}. Empty tables: {emptied or 'none'}")
        self.log(f"Found the marker and all {len(before)} tables")

    # --- cleaning up ------------------------------------------------------

    def remove(self, name):
        """Delete a restored copy. Refuses to touch anything else."""
        if not name.startswith(self.prefix):
            raise ValueError(f"refusing to delete {name}: it is not a drill copy")
        missing = (self.rds.exceptions.DBClusterNotFoundFault, self.rds.exceptions.DBInstanceNotFoundFault)
        try:
            members = self.cluster(name)["DBClusterMembers"]
        except missing:
            return
        self.log(f"Deleting {name}")
        for member in members:
            try:
                self.rds.delete_db_instance(DBInstanceIdentifier=member["DBInstanceIdentifier"], SkipFinalSnapshot=True)
            except (*missing, self.rds.exceptions.InvalidDBInstanceStateFault):
                pass  # already going

        def deleted():
            try:
                if self.cluster(name)["Status"] != "deleting":
                    self.rds.delete_db_cluster(DBClusterIdentifier=name, SkipFinalSnapshot=True)
            except missing:
                return True
            except self.rds.exceptions.InvalidDBClusterStateFault:
                pass  # still busy, so ask again
            return False
        self.wait(f"{name} to be deleted", deleted, minutes=30)

    def remove_leftovers(self):
        """A drill that was killed half way can't clean up after itself, so the next one does."""
        for page in self.rds.get_paginator("describe_db_clusters").paginate():
            for cluster in page["DBClusters"]:
                old = self.now() - cluster["ClusterCreateTime"] > timedelta(hours=3)
                if cluster["DBClusterIdentifier"].startswith(self.prefix) and old:
                    self.log(f"Found a leftover copy: {cluster['DBClusterIdentifier']}")
                    self.remove(cluster["DBClusterIdentifier"])


def report(cloudwatch, cluster_id, result):
    """Send the result to CloudWatch, where an alarm expects to hear from us."""
    metrics = [("Success", 1 if result else 0, "Count")]
    if result:
        metrics += [("RestoreTime", result["restore_seconds"], "Seconds"), ("BackupLag", result["backup_lag_seconds"], "Seconds")]
    cloudwatch.put_metric_data(Namespace="RestoreDrill", MetricData=[
        {"MetricName": name, "Value": value, "Unit": unit, "Dimensions": [{"Name": "Database", "Value": cluster_id}]}
        for name, value, unit in metrics])


def summary(cluster_id, result, error):
    if error:
        return f"## Restore drill failed\n\n`{cluster_id}`: {error}\n"
    return (f"## Restore drill passed\n\n| | |\n|---|---|\n| Database | `{cluster_id}` |\n"
            f"| Time to restore and verify | {result['restore_seconds'] / 60:.1f} minutes |\n"
            f"| Time until new data was covered by the backup | {result['backup_lag_seconds'] / 60:.1f} minutes |\n"
            f"| Tables checked | {result['tables']} |\n")


def main():
    import boto3

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cluster")
    parser.add_argument("--database", default="app")
    args = parser.parse_args()

    result = error = None
    try:
        result = Drill(boto3.client("rds"), boto3.client("rds-data"), args.cluster, args.database,
                       log=lambda text: print(f"{datetime.now():%H:%M:%S}  {text}", flush=True)).run()
    except Exception as problem:
        error = problem
    text = summary(args.cluster, result, error)
    print("\n" + text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as page:
            page.write(text)
    report(boto3.client("cloudwatch"), args.cluster, result)
    sys.exit(1 if error else 0)


if __name__ == "__main__":
    main()
