# Capacity and Scaling

Owner: Platform Engineering — Last review: 2026-05-20

## Autoscaling

Services scale horizontally on CPU: the autoscaler targets **60% average CPU**. Tier-1 services keep at least **3 replicas, one per availability zone**, at all times, even at night. Tier-2 services keep at least 2 replicas.

## Load tests

Every Tier-1 service is load tested at **twice its last year's peak traffic** before the peak season (end of November), and after any change to its architecture. A load test runs in the staging environment, never in production.

## Peak season review

Four weeks before the peak season, each Tier-1 team reviews with Platform Engineering: replica limits, database connection limits, and the capacity of the external providers they depend on.

## Scaling during an incident

Adding replicas is not a deployment: it is allowed during freeze windows. Changing node pools or database instance sizes needs approval from Platform Engineering, and from the Incident Commander during an incident.
