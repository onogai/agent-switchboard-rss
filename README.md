# Switchboard RSS

A lightweight, agent-oriented news and RSS MCP add-on for [Switchboard](https://github.com/onogai/agent-switchboard).

Screen new headlines cheaply, select relevant articles, and read only those articles. No LLM inside the service.

## MVP

- Named Google News searches and RSS/Atom sources, grouped and managed through MCP.
- Compact batch headline results (short IDs and titles; no URLs by default). Optional `include_url=true` on headline reads/search appends the stored feed link, without resolving or fetching the article.
- Independent named checkpoints, acknowledged only after successful processing.
- Ad hoc Google News search and batch article reading with lazy URL resolution.
- One container, SQLite, authenticated Streamable HTTP; no UI, external database or background scheduler.

See [Requirements](REQUIREMENTS.md) and [Architecture](ARCHITECTURE.md).

## Status

Initial SQLite catalog, checkpoints, Google News/RSS collection and compact normalization. Batch article reading uses googlenewsdecoder and Trafilatura. Seven MCP tools and a private Bearer-authenticated HTTP entry point are implemented. On-demand retention and a native Switchboard installation package are implemented. Live validation and production integration remain open.

Install dependencies with `python -m pip install -r requirements.txt`; run tests with `python -m unittest discover -s tests -v`.

Run locally with `python -m rss_addon.server` (loopback by default, port 8775). For non-loopback binding set `RSS_BIND_HOST` and `RSS_MCP_TOKEN_FILE` to a private token file. `RSS_DB` selects the SQLite path.

## Deployment

```bash
./switchboard addon https://github.com/onogai/agent-switchboard-rss.git
```

Approve the five working tools for the intended profiles; grant only interactive access to `manage_sources` and `manage_groups`. No preconfigured sources or groups are installed. RSS owns the data and bearer token; Switchboard only registers the integration.

### Standalone

Clone with `git clone --recurse-submodules https://github.com/onogai/agent-switchboard-rss.git` (after updates, run `git submodule update --init --recursive`). Run `./install_standalone.sh` from the checkout as a non-root Docker operator. It
creates a private bridge network and exposes MCP only at
`http://127.0.0.1:8775/mcp`. The client uses the bearer token stored in
`secrets/mcptoken` under the state directory. Default standalone state:
`$HOME/.local/share/switchboard-addons/rss`. Set
`SWITCHBOARD_ADDON_STATE_DIR` to an absolute retained state directory if needed.

Both entry points use the same deployment implementation. In integrated mode
Switchboard passes the instance name, state directory, network and host UID/GID.
The service does not publish ports in that mode. Its state is
`<deployment-root>/addons/<instance>/state/`, containing `data/rss.sqlite3`
and `secrets/mcptoken`; installer inventory lives outside that directory.
A deployment starts the service and checks health. A subsequent
`./switchboard addon update rss` selects the latest revision of the configured
ref; `./switchboard addon redeploy rss` uses the recorded commit. Retained
credentials and SQLite data are reused; a missing retained credential or
database is an error. No compatibility with the legacy installer is required.

Retention defaults to 30 days (configurable via `RSS_RETENTION_DAYS` in the service environment). Entries still visible in their source keep their IDs. Cleanup runs on demand at most hourly; unacknowledged history loss is explicit. Resynchronize an expired checkpoint with a new name and a chosen initial lookback. Stateless page cursors may expire after cleanup; restart the read.

## References

- [google-rss-mcp](https://github.com/ccw7463/google-rss-mcp) — functional reference only, not a fork or dependency.
- [feedparser](https://github.com/kurtmckee/feedparser) — RSS/Atom parsing candidate.
- [googlenewsdecoder](https://github.com/SSujitX/google-news-url-decoder) — Google News URL resolution (pinned protocol helpers).
- [Trafilatura](https://github.com/adbar/trafilatura) — article extraction.

Independent implementation. Prefer maintained libraries, review their licenses and retain required notices.
