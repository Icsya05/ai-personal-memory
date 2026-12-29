# Ordinary memory cloud capacity: 16 MiB candidate

The 16 MiB ceiling is an upper bound per encrypted ordinary memory vault, not allocated space. Long-task snapshots remain at 4 MiB; large external materials should use the separate download-link reference feature. The shared free service still has a finite database budget.

The client negotiates the limit. A legacy server remains at 4 MiB. An old client receives a fail-closed legacy read response for a larger vault and cannot overwrite it through the older RPC. Update both devices before relying on the larger capacity. A compressed ordinary snapshot may contain up to 24 MiB of clear data; the server only stores validated encrypted payloads. No old-client compatibility relaxation is made for long tasks.

## Candidate verification
- Node: negotiated write and read, exact limit, compressed clear cap and legacy behavior, ordinary and task sync regression.
- PGlite: SQL exact 16 MiB, oversized payload rejection, owner-bound compare-and-set, legacy refusal, cross-account and third-party OAuth denial.
- Isolated Edge: Windows and Android layout 16 MiB indicator and re-login through the new RPC; legacy 4 MiB; six account-boundary regressions.
- Hosted transport probe sent a synthetic 16 MiB request to a deliberately invalid RPC signature; PostgREST returned PGRST202, not HTTP 413. This indicates the gateway accepted that request body, but does not establish a successful authenticated large sync.

The SQL is a candidate, not an applied migration. Before release, review the actual production function signatures, ACLs and constraint names, coordinate with the private Site feature flag, deploy using the existing project, and verify large encrypted round-trip with a dedicated synthetic account and updated clients. Do not read or modify the owner's real memory in this capacity test.
