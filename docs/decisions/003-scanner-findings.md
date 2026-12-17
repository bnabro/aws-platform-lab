# 3. Security scanner findings we accept in dev

`trivy config .` reports these. Each is a choice, not an oversight.

| Finding | Why it's accepted in dev | Production |
|---|---|---|
| No deletion protection | Dev should be easy to throw away | On. It's the module's default |
| Storage uses the AWS-managed key | Data is encrypted. Our own key adds cost and no benefit here | Our own key, so access can be audited and backups shared with another account |
| No VPC flow logs | Nothing runs in the network yet | On |
| Alert topic not encrypted | Alerts hold no private data, and CloudWatch can't publish to a topic that uses the AWS-managed key | Our own key |
| Log group uses default encryption | Same as storage | Our own key |
| No Performance Insights | It isn't suited to a database that pauses | On |
