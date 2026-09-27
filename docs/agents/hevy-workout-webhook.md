# Hevy Workout webhook rollout

The receiver accepts `POST /webhooks/hevy`,
checks one `Authorization` header against the configured token, and expects a
JSON `workoutId` UUID. It limits request bodies to 4 KiB. Actual Hevy delivery
and compatibility with this contract have not been verified; begin in capture
mode and treat captured requests as untrusted input.

## Before rollout

1. Install the locked Python and Node dependencies with `uv sync --locked`
   and `npm ci`. Ensure the
   `.agents/skills/sync-hevy-workouts/SKILL.md` skill is present in this checkout;
   the worker fails clearly when it is missing. Review the migration and
   compare `npm run db -- current` with `npm run db -- heads`. If this database
   is at `e16a20260916` and the Hevy web metadata columns and VeSync weigh-in
   table are already present, stamp the manually applied VeSync branch with
   `npm run db -- stamp d9b6e5a8f12c`. Confirm both revision heads with
   `npm run db -- current`, then apply the merge and webhook table using
   `npm run db -- upgrade head`. Do not stamp a branch without first verifying
   its schema. Run `npm run db -- check` after migration and before starting
   the receiver. Live schema changes require Cameron's explicit authorization.
2. Add `HEVY_WEBHOOK_AUTH_TOKEN` to the sensitive Varlock configuration by
   running `uv run python scripts/set_hevy_webhook_token.py` yourself. Keep
   it out of unit files, command arguments, logs and reports. The receiver
   listens on `127.0.0.1:8792`; it must reject requests without the configured
   token before storing them.
3. Install the receiver user service from
   `deploy/systemd/fitness-hevy-webhook-receiver.service` and start it. Keep
   the worker stopped until public route validation. Confirm receiver health locally and verify that
   `npm run cli -- hevy-webhook status` reports an empty or pending inbox.
4. Route `/webhooks/hevy` through Tailscale Funnel to
   `http://127.0.0.1:8792/webhooks/hevy` using
   `tailscale funnel --bg --https=443 --set-path=/webhooks/hevy http://127.0.0.1:8792/webhooks/hevy`.
   The backend URL needs the full path because Funnel removes the matched
   prefix before proxying. The machine already serves public
   traffic on port 443: preserve the existing root route and other paths. Do
   not expose the receiver port directly. Verify public requests return 401
   without authorization and 400 for an authenticated malformed payload;
   neither request queues a job. Verify the existing root route still responds.
5. Register the public URL ending in `/webhooks/hevy` in Hevy Developer
   settings. Verify the saved URL and authorization token match without printing
   the token. Actual delivery remains unverified until a workout is saved.

For a user-level install, copy the receiver, worker, events service and timer units to
`~/.config/systemd/user/`, run `systemctl --user daemon-reload`, then
`systemctl --user enable --now fitness-hevy-webhook-receiver.service`. Run
credential-dependent CLI commands through
Varlock, for example `npm run cli -- hevy-webhook status`.

## Capture and enable processing

After public route and authentication checks, enable the worker with
`systemctl --user enable --now fitness-hevy-webhook-worker.service`. Inspect
the first real delivery, worker status, application logs, and generated reports.
Check the Workout ID, timestamp, resulting database row, and verified sync
outcome. Use the sync review artifacts and follow
[Sync Hevy Workouts](sync-hevy-workouts.md) for any workout import or
Hevy-to-True-Coach result decision. Do not treat webhook receipt as proof that
the workout/result sync completed.

The worker uses the existing Codex login and established Hevy workout sync
skill, then reruns the targeted
idempotent command to verify `complete`. Inspect status,
`reports/hevy-webhook/`, and logs after each initial run. Resolve a
`review_required` Workout in its sync review artifacts, then run
`npm run cli -- hevy-webhook retry HEVY_API_UUID` to queue another attempt.
Failed jobs retry with backoff up to five attempts.

Enable `fitness-hevy-events.timer` after confirming the database has an
established Hevy event checkpoint. It runs an hourly incremental sweep for
missed deliveries and later edits/deletions. The sweep follows the existing
checkpoint/retry rules in [Sync Hevy Workouts](sync-hevy-workouts.md); never
seed or rewind the checkpoint without review. The sweep skips an hour when a
webhook sync holds the shared `reports/hevy-webhook/sync.lock`.

## Stop and rollback

Stop the worker first so no new processing begins, then stop the receiver. Turn
off only the webhook path in the Tailscale route and remove the subscription in
Hevy Developer settings if it was registered. Preserve captured events and
reports for diagnosis; do not delete database rows or roll back a migration as
part of service rollback. If a schema rollback is needed, assess and authorize
it separately.

```bash
systemctl --user disable --now fitness-hevy-webhook-worker.service
systemctl --user disable --now fitness-hevy-webhook-receiver.service
systemctl --user disable --now fitness-hevy-events.timer
tailscale funnel --https=443 --set-path=/webhooks/hevy off
```

Example user-service commands (run only as part of an authorized rollout):

```bash
systemctl --user status fitness-hevy-webhook-receiver.service
systemctl --user status fitness-hevy-webhook-worker.service
journalctl --user -u fitness-hevy-webhook-receiver.service
journalctl --user -u fitness-hevy-webhook-worker.service
```
