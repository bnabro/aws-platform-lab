# 2. Test backups by restoring them

**Decision:** twice a week, restore the latest backup into a separate cluster, check the
data, record how long it took, and delete the copy.

**Why:** a backup job that reports success only proves that something was written. This
proves it can be read back, and gives a measured recovery time instead of a guess.

**Choices**
- **A full copy, not a clone.** Aurora clones are faster, but share storage with the
  original, so they would pass even if the backups were broken.
- **A fresh marker row.** It proves the backup is current, not just readable.
- **An alarm on silence.** GitHub can disable scheduled workflows on a quiet repository.
  The alarm goes off if no drill has passed for seven days, whatever the reason.
- **The drill can only delete its own copies.** The script refuses other names, the
  role only allows names containing `-drill-`, and a deny rule protects the original.

**Limits**
- It covers losing data or a cluster, not losing the region or the account. Copying
  backups to a second region and a separate account is the next step.
- It notices missing tables, and tables that come back empty. It does not compare every row.

**Results**

| Date | Result | Restore and verify | Backup covered new data after |
|---|---|---|---|
| 2026-12-17 | Failed at the check | (restore alone: 10.6 min) | 2.3 min |
| 2026-12-17 | Passed | 11.1 min | 4.8 min |

The first real run found a problem no test had: AWS reported SQL access on the restored
copy as enabled several minutes before it accepted queries, and the drill trusted that.
The drill now waits for a query that actually succeeds, and the tests include this case.
