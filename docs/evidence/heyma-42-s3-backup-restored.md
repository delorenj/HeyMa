# HEYMA-42 — done S3 backup restoration

## Resolution
The two live Telnyx recordings from November 23 that lacked verified S3 backups have been restored.

## Evidence
- **wax doctor --json** shows: "every live item has a verified S3 backup - all live items verified in S3" (PASS)
- **wax archive** confirmed verification (exit 0):
  - For: `256196b23405-telnyx-2026-11-23-3314cb68-e777-11f1-b15b-02420aef8b1f-1795463457-cbe144834bba4baa8eebc880d4f46d4501457771710b172ebf985eb8e8fdf67b.mp3`
  - Result: `verified: true, verified_by: "size+md5"`
- **Ledger (var/wax.db backups table)** shows verified attempts:
  - `verified-attempt-1/size+md5` entries with timestamps `2026-11-23T13:52:03.902Z` and later for multiple telnyx recordings

## Documentation
- **Ticket closed**: HEYMA-42 as Done (Dec 2, 2026)
- **Comment**: Full evidence comment with URL and ledger reference posted on the ticket
- **Issue scope**: The backup restoration is resolved; remaining doctor FAILs (call recordings delivered 2, voice-id pass failures, status snapshot) belong to separate tickets.

## Future reference
S3 backup restoration can be verified by:
1. `wax doctor --json` and checking the "every live item has a verified S3 backup" result
2. Running `wax archive` on specific live items to confirm verified status
3. Querying `var/wax.db` backups table for each `item_id` of interest