# 1. Aurora Serverless v2 for Postgres

**Decision:** use Aurora PostgreSQL Serverless v2, with a minimum capacity of zero in dev.

**Why**
- It pauses when nobody is using it, so an idle environment costs storage and little else.
- Storage is kept in three zones from the start, even with a single instance.
- Its Data API runs SQL over HTTPS with AWS permissions, so the restore drill can check
  a database that has no path to the internet.

**What we give up**
- The first query after a pause is slow, roughly 15 seconds. Fine for dev. Production
  should set a minimum above zero.
- Under steady load, a normal RDS instance is cheaper.

**Revisit when** the database stays busy most of the day.
