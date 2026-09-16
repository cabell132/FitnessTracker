# Concept2 ErgData integration

Researched 2026-09-10 using official documentation. No account accessed or live data changed.

## Verified documentation

ErgData automatically synchronizes with the Concept2 Online Logbook in both directions. Its first download retrieves the latest 50 workouts; subsequent synchronization continues thereafter. The integration point for this service is therefore the Online Logbook. [ErgData support](https://www.concept2.com/support/ergdata)

The following API facts come from the [official Logbook API documentation](https://log.concept2.com/developers/documentation/):

- Personal reading: long-lived token under Edit Profile → Applications → Concept2 Logbook API.
- OAuth: register a client and redirect; authorization-code/refresh grants; request `user:read,results:read` explicitly. Refresh tokens rotate and expire after one year.
- Production reading is permitted; writing requires development-server testing and approval.
- HTTPS; Bearer authentication; version header `Accept: application/vnd.c2logbook.v1+json`.
- `GET /api/users/me/results`: filters `from`, `to`, `type`, `updated_after`. The latter includes creations/updates on or after a GMT timestamp.
- Pagination: `number` defaults 50, maximum 250; `page` starts 1; response includes pagination metadata.
- `GET /api/users/me/results/{id}?include=strokes,metadata`: detail, splits/intervals, optional metrics and stroke data. Separate `/strokes` endpoint returns 404 when unavailable.
- `date` represents workout end; timezone/UTC fields can be null. Workout distance uses meters; time uses tenths-of-seconds; interval work excludes separately recorded rest.
- Stroke `t`/`p`: tenths-of-seconds; `d`: decimeters; cumulative time/distance reset each interval. Pace denominator: 500m rowing/skiing, 1000m cycling.
- `/export/{type}` supports CSV/FIT/TCX; missing stroke data can return 404.
- No current rate limit; abuse can lose access.
- Registered-client webhooks report additions, updates and deletions.

## Unverified or undocumented

No authenticated request was made, so Cameron's session availability, machine type, payload completeness, and personal-token permissions/expiry remain unverified. The [registration portal](https://log.concept2.com/developers/keys) redirects to login; its account-only setup screens were not inspected.

The reviewed [API documentation](https://log.concept2.com/developers/documentation/) does not establish webhook signatures/retry guarantees, a deletion polling feed, or a stable pagination snapshot. These are implementation questions, not guarantees to assume.
