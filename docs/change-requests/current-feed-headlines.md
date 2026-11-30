# Current feed headlines and checkpoint bootstrap

## Problem

`get_headlines` always applies an initial lookback (default 24h). A caller cannot simply read all items currently returned by a source. A fresh checkpoint with `since="2h"` returned only three Reuters headlines even though the source may contain many older items. An empty successful checkpoint read also lacks a batch ID; document this so agents do not interpret it as a failed refresh.

## Required behavior

Make `since` optional (omitted or null) in `get_headlines`. Keep existing explicit duration and absolute UTC timestamp support.

| Request | Result |
| --- | --- |
| No checkpoint, no since | All items present in the successful current source refresh, regardless of publication timestamp. |
| No checkpoint, explicit since | Existing historical lookback behavior. |
| New checkpoint, no since | All items present in the successful initial source refresh, regardless of publication timestamp. |
| New checkpoint, explicit since | Existing initial lookback behavior. |
| Existing checkpoint | Continue from its saved position; since must not reset the checkpoint. |

A current-feed result is the actual set of items returned by the refresh, not all retained rows, not an arbitrary longer lookback, and not merely observations added during the refresh. Previously observed items still present in the feed are included; retained items absent from the feed are excluded. Apply this independently per successful source, including sources selected through groups.

Preserve compact output, stable IDs, deduplication, source-specific errors, limits, pagination and explicit checkpoint ACK. An initial checkpoint selection must survive pagination and unacknowledged rereads, even when feed membership changes. Later observations continue to be eligible regardless of publication time. Failed sources must not advance their checkpoints. Existing persisted checkpoints and outstanding batches must continue to work after updating.

A successful read with no eligible items returns count=0 and has_more=false (no batch_id needed). An explicit error indicates a failed source; an empty sources map alone does not. Document this in the MCP tool description. Preserve `search_news` behavior.

## Acceptance tests

- A feed with old and recent published items returns all current items when since is omitted; explicit 2h returns only eligible historical items.
- An item retained in storage but no longer in the current feed is excluded from the current-feed bootstrap; an older already-observed item still in the feed is included.
- New checkpoints are independent; ACK of one does not advance another. A fresh checkpoint without since returns the current feed, and subsequent reads return new observations only.
- Initial snapshot pagination and repeated reads before ACK work even if membership changes; late arrivals remain eligible.
- Empty successful results and source failures are distinguishable; partial source failures do not advance failed streams.
- Existing explicit lookbacks, persisted checkpoints, outstanding ACKs and search_news continue to work.

Update the MCP description, README/architecture documentation and tests. Prefer the simplest implementation compatible with the existing SQLite observation and ACK model. Review current code and report any architectural concern before adding complexity.
