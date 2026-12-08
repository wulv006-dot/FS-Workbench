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

## Trap-C1 rollout order

1. After the source PR has merged and the rollout is authorized, deploy the seven Wave 1 backends first. Verify **each** backend speaks HTTP/1.1, reuses a connection and has an idle timeout of **45 seconds**. Check the running backend configuration and perform consecutive read-only requests with the same connection. The Nginx idle timeout is **15 seconds**, strictly below 45 seconds, so Nginx retires an idle connection before a backend can close it. Keep the existing upstream routing until every backend passes.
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

The active workspace JS URL under `workspace-native-20261006-8b7908ecad30` aliased to `admin-es-20261113-d1aa21c5bd5f/business.js` (SHA-256 `8262e4d7e3621bb9a839a3d8db4b79ae5039e453c2d466d3998866141e44e0f5`). The home and legacy workspace URLs also aliased to that Admin ES release. The separately built `ui-system/modules/native/business.js` is a different source and requires no matching change for this patch. A rollout must compose the asset split with the live business revision and reuse the authenticated workspace publisher.

Stage the split business module and its `business-assets/` directory together under a new `/dashboard/workspace-assets/<releaseId>/` URL. Generate exact GET/HEAD asset routes with the existing workspace auth subrequest and matching MIME types. The module resolves URLs relative to its browser module URL. Publish routes and files before switching the consuming shell.

The live game-monitor entry rewrote to `/dashboard/game-monitor/operations.html`, which aliased to `workspace-native-20261006-47142d13b7d2/game-monitor/operations.html` (SHA-256 `94364e3fed4ec20f68cf21fcd60983ec7fa77be4a1289297328e3a35f1c020d0`, 5,562 bytes). The split applies to the named FC calendar candidate. If publishing that candidate, stage its `index.html`, `monitor.js` and `game-guide.json` together alongside its existing integration scripts and image assets, with the same access policy as the page. Preserve the newer operations route and historical publication receipts.

Keep HTML `no-store` and JSON on the existing private revalidation policy, including navigation, registry, live data, map and guide payloads. Retain the private cache policy for versioned JS and media. `open_file_cache` stores filesystem lookup metadata. Every protected route still runs its original authorization.

## Payload sizes

Measured on Git bytes with gzip level 9 and mtime 0. Figures cover the changed entry payloads and exclude the existing shared CSS, scripts and data requests.

| Payload | Before raw | After raw | Before gzip | After gzip |
| --- | ---: | ---: | ---: | ---: |
| Business module | 759,779 B | 228,841 B | 429,336 B | 74,699 B |
| Game monitor HTML | 1,679,194 B | 87,615 B | 278,364 B | 19,001 B |
| Game monitor HTML + deferred startup script | 1,679,194 B | 673,982 B | 278,364 B | 149,698 B |

Business JS shrank 69.9% raw and 82.6% gzip (5.75×). Logos total 299,275 bytes across nine lazy images. The world map is a separate 120,589-byte JSON request when its panel renders. Game monitor HTML shrank 94.8% raw. Including its deferred startup script, initial raw bytes dropped 59.9% and gzip bytes 46.2%. The 1,004,470-byte guide/tool JSON is requested on drawer open.
