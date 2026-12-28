# Backups, and deleting a school's records

## Backups

The private repository `fiyox-backups` copies the live database every night, locks the copy with a passphrase, test-restores it, and deletes it after 30 days. Its README covers setup and restoring. The scripts live there, not here, because this repository is public: a backup must never be stored in it, not even as a workflow artifact.

Neon also keeps the last 6 hours of changes, which is the quicker way back from a very recent mistake.

## Deleting a school's records

1. The school downloads its data export while it can still sign in.
2. **Offboard** it on the Schools page. Sign-in stops at once; records stay.
3. Wait 7 days. Until the records are deleted, **Reopen school** under Closed schools undoes step 2. The system enforces this, in case of a mistake or a change of mind.
4. **Delete records permanently** under Closed schools. This removes every row belonging to the school from every table and cannot be undone.
5. Copy the confirmation and send it to the school.

What remains is one platform audit entry with the school's name, the dates and record counts. It holds no personal details. Backups made before the deletion expire within 30 days. **If an older backup is ever restored, delete the school's records again.**

Requests in the demo list are not part of a school's records and are not removed by this.

A new table is covered automatically if it has a `school_id` column. `tests/test_erase_school.py` fails if one is added without it.

Payments and the audit log are append-only in the database: a delete, or a change to an amount, date, reference or bill, is refused even for someone with direct database access. Only step 4 lifts this, for that one transaction.

## What stays on a device after sign-out

Signing out, or being signed out after 30 minutes idle, clears the pupil data saved for offline use. Two things can remain:

- Work entered offline and not yet sent. It stays until the same person signs in on that device, and nobody else can see it in Fiyox or send it. The same goes for a test answer not yet sent.
- Files someone downloaded, such as report cards or the Excel export. Fiyox cannot remove those.
