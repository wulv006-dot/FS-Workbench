# 187 Nginx delivery and upstream reuse

The 2026-12-08 readback showed Nginx 1.26.1 with `worker_connections 1024` and an HTTP-context `include /etc/nginx/conf.d/*.conf`. The default HTTP/HTTPS server is in `conf.d/iggm-web.conf`. Retain its existing auth, rewrites, request body policy and proxy timeouts.

| Existing upstream and route | Named upstream |
| --- | --- |
| `127.0.0.1:8895`, `/__auth/` and its auth subrequests | `auth_portal_8895` |
| `127.0.0.1:8931`, workspace range and advisor routes in the business and formal navigation includes | `fs_business_range_8931` |
| `127.0.0.1:8930`, `/dashboard/fs-home/today.json` | `fs_today_api_8930` |
| `127.0.0.1:8879`, `/api/fc27/cloud/` | `fc27_cloud_api` |
| `127.0.0.1:8936`, `/bots/` in `bot-console.locations.conf` | `bot_console_8936` |
| `127.0.0.1:8932`, `/dashboard/tasks/api/` in `taskboard.locations.conf` | `taskboard_8932` |
| `127.0.0.1:8897`, `/mlb/` | `mlb_online_8897` |

The live proxy locations on December 8 used the following includes. Keep location modifiers, URI suffixes, query forwarding, access checks and the existing stream buffering settings when switching their upstreams.

| File under `/etc/nginx/` | Port | Locations |
| --- | --- | --- |
| `conf.d/iggm-web.conf` | 8895 | `/__auth/access/`, `/__auth/`, `/__auth_verify`, `/__rpg_console_verify`, `/__auth_verify_deploy`, `/__fc27_verify` |
| `conf.d/iggm-web.conf` | 8879, 8930, 8897 | `/api/fc27/cloud/`, `/dashboard/fs-home/today.json`, `/mlb/`, respectively |
| `fs-navigation-formal-analytics-20261006.locations.conf` | 8895 | `/__nav_formal_native_session`, `/dashboard/management/targets.json`, `/__management_monthly_review_access`, `/dashboard/management/daily-v2.json`, `/dashboard/management/config/` |
| `fs-navigation-formal-analytics-20261006.locations.conf` | 8931 | `/dashboard/fs-home/advisor.json`, `/dashboard/boss-api/insight`, `/api/hermes/conversations` and its slash-prefixed child routes, `/dashboard/channel-effects/data.json`, `/dashboard/users/{live-orders,data,private,search}.json`, `/dashboard/users/fc-audience/` |
| `fs-navigation-preview-20261006.locations.conf` | 8895 | `/__nav_preview_native_session`, when the preview include is enabled |
| `fs-business-range.locations.conf` | 8931 | `/dashboard/fs-home/range.json` |
| `bot-console.locations.conf` | 8936 | `/bots/` |
| `taskboard.locations.conf` | 8932 | `/dashboard/tasks/api/` |

The formal user orders location passes `/users/live-orders$is_args$args`. Keep that expression when changing the authority. When a location has no local `proxy_set_header` directives, explicitly carry forward any inherited custom headers before adding the Connection override because location-level proxy headers replace the inherited list.

## Trap-C1 rollout order

1. After the source PR has merged and the rollout is authorized, deploy the seven Wave 1 backends first. Verify **each** backend speaks HTTP/1.1, reuses a connection and has an idle timeout of **45 seconds**. Check the running backend configuration and perform consecutive read-only requests with the same connection. The Nginx idle timeout is **15 seconds**, strictly below 45 seconds, so Nginx retires an idle connection before a backend can close it. Keep the existing upstream routing until every backend passes.

   Include the tracked `opt/mlb-online/static_path.py` with `mlb_server.py`. The December 8 live MLB tree did not have that helper. Install the portal and registration bridge together, and retain the live bot-console extension modules, console assets and guard bridge during the service file update.
2. Capture the current Nginx files and the five current sysctl values for rollback. Stage the files below a dedicated directory such as `/etc/nginx/fs-wave1/`. Include them explicitly from the corresponding context. The wildcard in `conf.d` is for files valid in the `http` context.

   | Context | File |
   | --- | --- |
   | Main, outside `events` and `http` | `worker-limits.conf` |
   | Inside the existing `events` block, replacing `worker_connections 1024` | `worker-connections.conf` |
   | Inside `http` | `upstreams-keepalive.conf`, `delivery-tuning.conf` |
   | Default server in `iggm-web.conf` | `deny-auth-batch.locations.conf` |
   | Each selected upstream's existing HTTP proxy location | `proxy-keepalive.conf` |

   Change only the authority in each selected `proxy_pass`. For example, `http://127.0.0.1:8931/range` becomes `http://fs_business_range_8931/range`. Preserve URI suffixes, trailing slashes and existing proxy headers. Replace any existing local HTTP version and Connection directives with the snippet. Keep upgraded connections on their original configuration. If `tcp_nodelay` or another delivery directive already occurs in the same context, replace it to avoid duplicate directives.
3. Run `nginx -t` on the staged configuration with the real include graph. After it succeeds, activate and reload Nginx, then install and apply the dedicated sysctl file with `sysctl -p /etc/sysctl.d/99-fs-187-sockets.conf`. Read back the effective settings. `tcp_fin_timeout` governs orphaned FIN_WAIT_2 sockets. `tcp_tw_reuse=1` is the Linux 3.10 boolean setting. Compare the requested ephemeral range with reserved ports for the actual host before applying.
4. Verify protected routes still require the original identity and `/__auth/verify-batch` returns 404 over the default HTTP and HTTPS entry points. Verify read-only requests across all seven upstreams, including following a 15-second idle period. On regression, restore the captured Nginx configuration and sysctl values, run `nginx -t` and reload before rolling back any backend.

## Static assets

The `/dashboard/workspace-assets/` URL is served from `/var/lib/fs-navigation-formal-static/` through exact routes in `fs-navigation-formal-analytics-20261006.locations.conf`. On December 8 the three active business URLs resolved to the `admin-es-20261113-d1aa21c5bd5f` package and sent `no-cache` via `expires -1`. Their bytes matched the three pre-split dashboard-refresh modules. The four consuming shells came from `fs-shared-ui-cache-33d3ef6e0b91`.

From the merged checkout, run `python ui-system/prepare_business_assets.py --capture CAPTURE --output NEW_STAGE --business-index-sha256 HASH`. Use the live SHA-256 of `/var/www/dashboard/index.html` for `HASH`. Supply the captured formal include as `formal.conf` and the four live `shell.js`, `home-shell.js`, `legacy-shell.js` and `homepage-shell.js` files. Keep capture and stage files outside the repo. The generated stage uses the existing `release_ui.py` publisher. Its manifest pins the business index, four old shell files, three old business modules and the formal include baseline. Review the stage and run the publisher's `inspect` before authorized apply.

The stage installs the three split dashboard-refresh modules and their shared nine PNGs and `world.json` in a new content-hashed `/dashboard/workspace-assets/business-split-<hash>/` package. Exact GET/HEAD routes retain the existing workspace auth subrequest and return `Cache-Control: private, max-age=2592000, immutable` with the matching MIME type. The publisher installs the new static files before switching the shell aliases in the formal include. Each shell retains its live navigation, CSS, Google and session wiring. The affected entry HTML and business fragments use `no-store`. Navigation, registry and live data JSON keep their existing revalidation policies. Validate cache headers and response types with authorized GET and HEAD, unauthorized access, and on a missing asset before rollback or completion.

The live game-monitor entry rewrote to `/dashboard/game-monitor/operations.html`, which aliased to `workspace-native-20261006-47142d13b7d2/game-monitor/operations.html` (SHA-256 `94364e3fed4ec20f68cf21fcd60983ec7fa77be4a1289297328e3a35f1c020d0`, 5,562 bytes). The split applies to the named FC calendar candidate. If publishing that candidate, stage its `index.html`, `monitor.js` and `game-guide.json` together alongside its existing integration scripts and image assets, with the same access policy as the page. Preserve the newer operations route and historical publication receipts.

`open_file_cache` stores filesystem lookup metadata. Every protected route still runs its original authorization.

## Payload sizes

Measured on Git bytes with gzip level 9 and mtime 0. Figures cover the changed entry payloads and exclude the existing shared CSS, scripts and data requests.

| Payload | Before raw | After raw | Before gzip | After gzip |
| --- | ---: | ---: | ---: | ---: |
| Business module | 759,779 B | 228,841 B | 429,336 B | 74,699 B |
| Game monitor HTML | 1,679,194 B | 87,615 B | 278,364 B | 19,001 B |
| Game monitor HTML + deferred startup script | 1,679,194 B | 673,982 B | 278,364 B | 149,698 B |

Business JS shrank 69.9% raw and 82.6% gzip (5.75×). Logos total 299,275 bytes across nine lazy images. The world map is a separate 120,589-byte JSON request when its panel renders. Game monitor HTML shrank 94.8% raw. Including its deferred startup script, initial raw bytes dropped 59.9% and gzip bytes 46.2%. The 1,004,470-byte guide/tool JSON is requested on drawer open.
