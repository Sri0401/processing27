# 0012: Building-level row access and tag-based masking on Snowflake, declared in dbt

**Status:** Accepted

## Context
On PostgreSQL, access control is by schema: BI sees the marts and nothing else ([ADR 0005](0005-layering-and-access-control.md)). Real estates teams need finer control:
- A faculty or zone estates manager should see their own buildings, not the whole campus.
- The price of each job and the contractor who did it are commercially sensitive. Monthly spend totals are not.

Snowflake has row access policies, masking policies and object tags for this. But dbt recreates every mart on each run, which drops whatever was attached to the old table.

## Decision
**Policies are owned centrally and applied from dbt.**
- `warehouse/snowflake/governance.sql` creates a `GOVERNOR` role and a separate `SMART_CAMPUS_GOVERNANCE` database. GOVERNOR owns the row access policy, the `sensitivity` tag, the masking policies and the access list.
- TRANSFORMER, which runs dbt, gets only `APPLY` on the policy and the tag. Engineers can attach governance but cannot weaken it.
- Keeping the policies outside `SMART_CAMPUS` means CI clones share them instead of copying them ([ADR 0011](0011-snowflake-ci-clones.md)).

**Rows.**
- `BUILDING_ROWS` lets a session see a building if a role in it has an entry in `building_access`, where `'*'` means every building.
- REPORTER has `'*'`. EDUCATION_ESTATES has the 83 Education buildings.
- TRANSFORMER sees every row, so models and tests are never silently filtered.

**Columns.**
- The four per-job fields on `fct_work_orders` (contractor, labour, material and total cost) carry the tag `sensitivity = 'commercial'`.
- The tag holds one masking policy per data type. Only FINANCE_ANALYST and TRANSFORMER see the values: costs are NULL for everyone else, and the contractor is `***`.
- Because the masking is tag-based, classifying a new column is one line of YAML, and no policy has to be attached to it.

**Declared in dbt.**
- Every mart has `meta: {row_access: building_id}` from `dbt_project.yml`. `dim_date` and `mart_telemetry_rejects` opt out in their YAML.
- Columns are classified with `meta: {sensitivity: commercial}`.
- A post-hook (`macros/governance.sql`) attaches both after each build. On PostgreSQL it does nothing.

## Consequences
- **Protection is the default.** A new mart is filtered by building unless it opts out. If it has no `building_id` column, the build fails rather than publishing an unfiltered table.
- **Who sees what is reviewed as data.** Role-to-building mappings change in `building_access` without a dbt deployment.
- **Aggregates stay useful.** Masking happens when the data is read, so marts built by TRANSFORMER from masked columns hold the real totals.
- **Secondary roles count.** `IS_ROLE_IN_SESSION` also checks secondary roles, and Snowsight turns all of them on by default. To see what one role sees, `USE SECONDARY ROLES NONE` first.
- **Edition and portability.** It needs Snowflake Enterprise edition. The PostgreSQL deployments keep schema-level access only. Row-level security there would be a separate policy layer and is out of scope.
