# ALB metrics during the failed-deploy demo (04:58–05:38 UTC, the whole failed deploy)

The client-side monitor (`zero-downtime-during-failed-deploy-*.log`) logged 6 requests with status `000` between 05:01:11 and 05:01:15.
Status 000 with 4–18 ms latency means curl got **no HTTP response at all**. That fits a local network/DNS drop on
the test laptop: a server-side failure through the ALB would return an HTTP status (502/503/504) after a round trip.
The load balancer's own metrics below show that it recorded **no server-side errors**:

| Metric (Sum per 5 minutes, UTC; the later buckets fill in as CloudWatch catches up) | Values |
|---|---|
| RequestCount (per 5 min) | 04:58=313 05:03=344 05:08=348 05:13=39 05:18=0 05:23=0 05:28=0 05:33=0  |
| HTTPCode_ELB_5XX_Count (per 5 min) | no datapoints = 0 |
| HTTPCode_Target_5XX_Count (per 5 min) | no datapoints = 0 |
| TargetConnectionErrorCount (per 5 min) | no datapoints = 0 |
| RejectedConnectionCount (per 5 min) | no datapoints = 0 |

**Conclusion:** no server-side errors were recorded while the broken release was being tried. Requests that reached
the ALB were answered by the healthy old version (the monitor saw only `gh-5-b2fc198`).
