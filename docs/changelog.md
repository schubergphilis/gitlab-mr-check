## v1.6.1 (2026-07-14)

### Bug Fixes

- detect indirect merges reliably and mark them passed

## v1.6.0 (2026-07-14)

### Bug Fixes

- resolve pip-audit findings for click, msgpack, and pip

### Features

- handle indirect merges and non-trunk MRs in 4-eyes audit

## v1.5.0 (2026-06-01)

### Bug Fixes

- update deps for audit ccv's
- **audit**: push MR filters to GitLab to prevent 504 timeouts

## v1.4.2 (2026-05-08)

### Bug Fixes

- **audit**: preserve project name alongside lazy Project handle

## v1.4.1 (2026-05-08)

### Bug Fixes

- **ci**: add least-privilege token permissions to publish detect job

## v1.4.0 (2026-04-28)

### Features

- **security**: add expiry date for CVE-2026-3219
- **mr**: add additional fields to MRApprovalResult

## v1.3.0 (2026-04-24)

### Bug Fixes

- **release**: handle empty UV_PUBLISH_* vars for OIDC users

## v1.2.0 (2026-04-24)

### Bug Fixes

- **audit**: exclude archived projects from listing

## v1.1.0 (2026-04-24)

## v1.0.0 (2026-04-24)

### Features

- **pyscn**: add complexity thresholds for analysis
- **bin**: add new CLI scripts for various tools
