# Watched sync

Run this as a separate PlexGuard process. It leaves the torrent cleaner entrypoint unchanged. Use Python 3.13 with the standard library, or the project image with command `python -Bu /app/plexguard/watched.py --serve`. Without --serve it previews the reconciliation and only initializes the local state schema.

Mount a persistent writable /state directory and these read-only files under /run/secrets.

- profile contains the Jellyfin user UUID.
- jellyfin contains a dedicated API key.
- webhook contains a random secret of at least 32 characters.
- radarr.xml and sonarr.xml contain the respective ApiKey element.

Set BIND_ADDRESS to the internal host bridge reachable by Jellyfin. Restrict port 39867 to that bridge. Set JELLYFIN_URL, RADARR_URL and SONARR_URL to trusted local endpoints when changing the default host ports. No logs, media folders or Jellyfin database mounts are required.

In Jellyfin Webhook create a generic notification for PlaybackStop on movies and episodes only. Use POST /watched with X-Watched-Key equal to the webhook secret. Keep send-all disabled. Use this JSON template.

```json
{"NotificationType":"{{NotificationType}}","ItemType":"{{ItemType}}","UserId":"{{UserId}}","ItemId":"{{ItemId}}","PlayedToCompletion":"{{PlayedToCompletion}}"}
```

Only completed items on the selected profile with no resume point can disable monitoring. Movies require the same path or both TMDb and IMDb. Episodes require season and episode numbers plus matching file or episode TVDb ID. Conflicting IDs are skipped. The handler never changes a series or quality profile, removes media or cancels existing downloads.

The persistent queue retries API failures with increasing delays. On startup the service checks played items again and skips already processed viewings. Unmatched items are reconsidered at startup. Inspect container output for counts and errors. If the Jellyfin bridge address changes, update both the receiver bind address and webhook destination.

Run `python -m unittest -v test_watched` from the repository root.
