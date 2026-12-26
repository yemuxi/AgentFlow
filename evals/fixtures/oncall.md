# Dispatch playbook (fictional training fixture)
P1: lost data. Page Orion in 5 min. Acknowledge in 10 min.
P2: degraded search. Page Delta in 30 min. Acknowledge in 45 min.
P3: incorrect labels. File a ticket in Atlas. No page.
# Rollout
Freeze on Friday. Override requires both Marin and Wei.
Enable Aurora in 2%, 10%, 50%, 100% stages; wait 20 min between stages.
If p95 exceeds 420 ms for 3 minutes, revert and notify Cedar.
Keep audit events for 45 days; erase debug samples after 24 hours.
# Regions
West: local time UTC-7, escalation team Juniper.
East: local time UTC+8, escalation team Maple.
