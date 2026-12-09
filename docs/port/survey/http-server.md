# Survey: `http-server` – embedded HTTP server and plugins

The agent embeds an HTTP server (default port 62354, `legacy/lib/GLPI/Agent/HTTP/Server.pm:41`)
that is built at daemon start and driven from the main event loop. It has a small fixed
routing core and a plugin system: `BasicAuthentication`, `SSL`, `Test`, `Inventory`,
`Proxy` and `SecondaryProxy`. The plugins handle, respectively, Basic-Auth gatekeeping,
TLS upgrade, a health check, remote on-demand inventory, and acting as a proxy for
downstream agents that cannot reach the GLPI server directly.

## Architecture (as it stands)

- **Construction and lifecycle.** `GLPI::Agent::Daemon::loadHttpInterface()` builds the
  server with `logger`, `agent`, `htmldir` (`<datadir>/html`), and the `httpd-ip`,
  `httpd-port`, `httpd-trust` config keys; `no-httpd` disables it; restarts only occur
  when `needToRestart()` reports an ip/port/plugin change
  (`legacy/lib/GLPI/Agent/Daemon.pm:840-880`). `needToRestart()` re-seeds the trust cache
  (`legacy/lib/GLPI/Agent/HTTP/Server.pm:742`). `stop()` closes listeners (`Server.pm:774`).
- **Event loop.** The daemon's main loop calls `$server->handleRequests()` inside `eval`
  with `$SIG{PIPE} = 'IGNORE'`, roughly once per second; a successful accept shortens the
  daemon's sleep (`legacy/lib/GLPI/Agent/Daemon.pm:596-621`). `handleRequests()` itself
  polls each plugin's `timer_event()` (`Server.pm:802-807`, default `time + 60`), accepts
  one connection per dedicated port then the main port, extracts the client IP from
  IPv4/IPv6 via `Socket::inet_ntop`/`inet_ntoa` (`Server.pm:825-830`, `877-883`), and
  dispatches through `_handle()`.
- **Listener setup.** `init()` opens one `HTTP::Daemon` socket per configured listener
  (`ReuseAddr`, `ReusePort` disabled on MSWin32, `Timeout 1`, `Blocking 0`), plus an
  optional `IO::Poll` (`Server.pm:597-714`). The `SSL` plugin is special-cased: its
  `ports` list either replaces the main port or gets dedicated listeners recorded in
  `$self->{listeners}{$port}` (`Server.pm:637-677`). Any other plugin whose `port`
  differs from the main port gets its own listener (`Server.pm:681-714`).
- **Request handling.** `_handle()` routes: `GET /` → `_handle_root` (index page,
  `Server.pm:305`); `GET /logo.png`, `/site.css`, `/favicon.ico` → static files from
  `htmldir` (`Server.pm:183`); `GET /deploy/getFile/./../([\w\d/-]+)` → `_handle_deploy`
  (`Server.pm:402`, sha512-verified lookup of shared fileparts in each target's
  `<storage>/deploy/fileparts/shared/`, 501 if `Digest::SHA` unavailable); plugin
  `urlMatch` dispatch in priority order (`Server.pm:199-207`); `GET|OPTIONS /now[/*]` →
  `_handle_now` (`Server.pm:448`); `GET /status` → `_handle_status`, a plain
  `status: <state>` text response (`Server.pm:565`); anything else 400 (`Server.pm:156-241`).
- **Keep-alive.** A `MaxKeepAlive` counter of 8 (`Server.pm:28`) allows a connection to
  stay open only after 200, 204 or 401 responses (`Server.pm:234`).
- **Concurrency model.** The core server is single-process, but the `Proxy` plugin forks
  one child per incoming proxy request (`Proxy.pm:247`, `fork_exit` at `Proxy.pm:260`),
  and the SSL upgrade also happens in a forked child (`Server.pm:839`, `892`,
  `fork(name => "ssl-request")`). Children talk back to the parent through
  `$agent->forked_process_event(...)` strings, consumed by `events_cb()` callbacks
  registered on the daemon (`Daemon.pm:486`, `53`; the daemon also fires an empty
  `events_cb()` each loop "to permit sanity checks", `Daemon.pm:606-609`).

## Trust model

`_handleTrustedAddressesCache()` builds a cache of trusted addresses from the `httpd-trust`
config entries and the resolved host names of every server target's URL
(`URI->host()` + `GLPI::Agent::Tools::Network::compile()`), refreshed every
`TRUSTED_CACHE_TIMEOUT` = 60 s (`Server.pm:25`, `92`). `_isTrusted()` checks the client IP
against that set with `isPartOf()` (`Server.pm:579`, `Tools/Network.pm:249`; `compile()`
is `Tools/Network.pm:236` — cross-area, tools-common). When a plugin sets
`forbid_not_trusted`, untrusted clients get 403 and rate-limited clients 429 *before* any
TLS handshake, sent via raw `send_status_line` (`Server.pm:243`, `851`).

## Plugin framework (`Plugin.pm`, 361 lines)

- Base class inherits from `GLPI::Agent::Config` (`Plugin.pm:6`); `_confdir` is resolved
  from the agent config or `./etc ../etc ../../etc` (`Plugin.pm:32-39`).
- `init()` applies `defaults()`, loads `<confdir>/<config_file()>` via
  `loadFromFile()`, and parses `forbid_not_trusted` (`Plugin.pm:47-79`).
- Overridable API: `priority()` (10, `Plugin.pm:82`), `url()` (`Plugin.pm:95`),
  `supported_method()` (GET only, `Plugin.pm:111`), `port()` (0 = main port,
  `Plugin.pm:121`), `disabled()`/`disable()` (`Plugin.pm:129`/`135`), `config()`
  (`Plugin.pm:169`), `urlMatch()`/`handle()`/`timer_event()` stubs
  (`Plugin.pm:181-187`), and `rate_limited()` — a per-client-IP sliding window using
  `maxrate`/`maxrate_period` (default 3600 s) with 10 s log throttling
  (`Plugin.pm:189`). Logger helpers `error`/`info`/`debug`/`debug2` at `Plugin.pm:145-167`.
- Discovery: `Server.pm` globs `*.pm` next to itself, skips `Plugin.pm`, instantiates
  each with `server => $self`, calls `init()`, drops disabled plugins and sorts by
  `priority()` descending (`Server.pm:49-87`). `plugins_list()` reports "disabled" or the
  config dump per plugin (`Server.pm:720`).

### Built-in plugins

**BasicAuthentication** (152 lines) — `priority()` 100 so it runs first
(`BasicAuthentication.pm:11`). Matches `url_path_regexp` (default `.*`, i.e. every
request, `BasicAuthentication.pm:19`). Config `basic-authentication-server-plugin.cfg`
(`:28`); defaults `disabled=yes`, `realm=GLPI Agent`, `maxrate=600`,
`maxrate_period=600` (`:31-44`); auto-disables if enabled without both user and password
(`:55-59`). Accepts GET and POST (`:72`). Handler: no `Authorization` header → 401 with
`WWW-Authenticate: Basic realm="..."` (`:86-94`); valid credentials → returns 0 so the
next plugin handles the request (`:97`); bad credentials → 403 (`:99`). Credential check
is a plain base64 `user:password` string equality with no timing-safe comparison
(`:103-113`).

**SSL** (223 lines) — config `ssl-server-plugin.cfg` (`SSL.pm:20`); defaults
`disabled=yes`, `ports=0`, `ssl_cert_file`/`ssl_key_file`/`ssl_cipher` (`:23-34`). `init()`
resolves cert/key relative to confdir (key defaults to the cert path, `:74`), splits the
port list (`:78`), requires `IO::Socket::SSL` and builds an `SSL_Context` with
`SSL_version` set from `ssl_cipher` (`:93-98`); enables OpenSSL debugging when the logger
is the stderr backend and debug level ≥ 2 (`:101-105`). `upgrade_SSL()` (`:108`) builds a
hybrid `HTTP::Daemon::ClientConn::SSL` package (multi-ISA over `IO::Socket::SSL` and
`HTTP::Daemon::ClientConn`, `:121-127`), does `start_SSL` with `SSL_reuse_ctx`
(`:156`), and sets a `_ssl_no_shutdown` flag so the SSL session is only shut down when
the socket is *last* closed — needed because the parent keeps the socket while a forked
child (Proxy request) still uses it (`:151-177`; flag set/cleared by
`Proxy.pm:245`, `:298`). POD documents generating a self-signed
cert with `openssl req -x509 -newkey rsa:2048 ...` (`:220-223`).

**Test** (71 lines) — matches `^/test/([\w\d/-]+)?$`, returns 200 with empty body
(`Test.pm:13`, `:29`). Config `server-test-plugin.cfg`; defaults `disabled=yes`,
`configtest=test`, `port=0`.

**Inventory** (299 lines) — config `inventory-server-plugin.cfg`
(`Inventory.pm:28`); defaults `disabled=yes`, `url_path=/inventory`, `port=0`,
`token` unset, `session_timeout=60`, `no_compress=no`, `maxrate=30`,
`maxrate_period=3600` (`:32-45`). Not published on the index page (`url {}`, `:47-48`).
Requires a `token` when enabled, else disables itself (`:59-63`). Uses a
`GLPI::Agent::Target::Listener` for session state (`:75-78`). `handle()` (`:84-226`):
`/inventory/apiversion` → 200 with `$VERSION` (`:90-101`); all other requests need an
`X-Request-ID` header (`:103-109`); the session key is `"{id}@[clientIp]"`
(`:111`); `/inventory/session` returns 200 with an `X-Auth-Nonce` header and the literal
body "waiting inventory request..." (kept non-empty for LWP keep-alive, `:136-147`);
`/inventory/get` verifies `X-Auth-Payload` against the nonce and shared token via
`$session->authorized(token, payload)` (`:150-153`), always cleans the session up
(`:156`), then runs `GLPI::Agent::Task::Inventory` inline with `$SIG{CHLD}` temporarily
ignored (`:168-180`) and returns `$target->inventory_xml()` (`:188`). Compression honours
the `Accept` header: `application/x-compress-zlib` via `Compress::Zlib::compress`
(RFC 1950, `:193-197`) or `application/x-compress-gzip` by writing a temp file and
running **`gzip -c <file>`** externally, reading all lines back (`:198-211`).
`timer_event()` calls `$target->keep_sessions()` (`:228-231`).

**Proxy** (879 lines, `$VERSION = "3.2"` `Proxy.pm:25`) — the biggest plugin. Config
`proxy-server-plugin.cfg` (`:41-43`); defaults (`:45-62`): `disabled=yes`,
`url_path=/proxy`, `port=0`, `only_local_store=no`, `local_store=''`, `prolog_freq=24`,
`max_proxy_threads=10`, `max_pass_through=5`, `glpi_protocol=yes`, `no_category=''`,
`maxrate=30`, `maxrate_period=3600`, `forbid_not_trusted=no`. Matches
`^<url_path>/(apiversion|glpi)/?$` (`:91`); accepts GET and POST (`:67-75`); not
published on the index (`url {}`, `:65`). When there is no server target and
`glpi_protocol` is on, it forces `only_local_store` (`:98-101`). Registers an
`events_cb()` on the daemon (`:108-110`).

- `handle()` (`:215-263`): reads `GLPI-Request-ID` (must match `^[0-9A-F]{8}$`,
  `:221-222`); `apiversion` → 200 text/plain `$VERSION` (`:225-236`); enforces
  `max_proxy_threads` via `$agent->forked(name)` → 429 (`:239-242`); flags
  `no_ssl_shutdown` on SSL client sockets (`:245`); forks (`:247`), handles, closes and
  `fork_exit()`s (`:252-260`).
- `events_cb()` (`:113-213`): with no event, expires pending-request timeouts (1 h
  keep-alive, `:177`) and triggers pending-status refreshes; with events, consumes
  `PROXYREQ,<pluginname>,<reqkey>,<dump>` strings produced by forked children
  (`forked_process_event`): a JSON dump stores a `GLPI::Agent::Protocol::Answer` keyed by
  `reqkey` (a `pending` status schedules an update after `expiration`, `:167-181`); a
  numeric dump feeds a 30-entry timing history used to estimate `expiration`
  (`:185-200`); `DELETE` drops the stored answer (`:201-208`).
- `_handle_proxy_request()` (`:286-417`): enforces `GLPI-Proxy-ID` limits — more than
  `max_pass_through` comma entries → 403 `LIMITED-PROXY`; the proxy's own agentid in
  the list → 404 `PROXY-LOOP-DETECTED` (`:303-327`). A `GET` with `GLPI-Request-ID`
  fetches a pending request's status (`reqkey = requestid@agentid`); the final (non-202)
  answer is then dropped and a `DELETE` event posted (`:337-353`). URL query
  `action=getConfig` → 200 `{}` (`:356-367`), other queries → 403 (`:368-371`).
  `Content-type` and body are mandatory (`:374-383`), as is agent configuration
  (`:385-388`). `application/x-compress*` bodies are decompressed via
  `GLPI::Agent::HTTP::Client::uncompress()` (cross-area, http-client) and re-labelled
  json/xml/plain by sniffing the first bytes (`:391-404`). `application/json` →
  `_handle_glpi_protocol_request()` (`:407`), `application/xml` →
  `_handle_legacy_protocol_request()` (`:412`), else 403 (`:415-416`).
- `_handle_glpi_protocol_request()` (`:419-581`): the body must parse as a
  `GLPI::Agent::Protocol::Message` with a `deviceid` (`:430-443`). If `local_store` is
  set (and exists) and the action is not `contact`, the raw JSON is stored as
  `<local_store>/<deviceid>.json` with a byte-size verification (`:457-482`). With
  `only_local_store` or no server targets, it answers `ok` immediately; `contact` gets a
  merged answer with `tasks.inventory`, a `disabled` task list and `prolog_freq`
  expiration (`:484-503`). Otherwise it invents a random 4-byte hex `requestid`
  (`:508-510`), returns **202 ACCEPTED** `pending` with `expiration` (default 10 s,
  tuned by the timing history, `:516-523`) to the client, then forwards the message to
  every GLPI server target with `GLPI::Agent::HTTP::Client::GLPI` (`pending => "pass"`,
  OAuth per target, `:536-557`), updating `prolog_freq` from a successful `contact`
  (`:559-563`), and posts timing/answer events back to the parent (`:569-578`).
- `_handle_legacy_protocol_request()` (`:583-764`): the OCS XML protocol. Body must
  start with `<?xml` and parse via `GLPI::Agent::XML` (`:592-604`); `QUERY` must be
  `PROLOG|INVENTORY|NETDISCOVERY|SNMPQUERY` (`:609-619`); `DEVICEID` is required and
  must match `^[\w\-\.]+$` (`:621-631`). `PROLOG` + `only_local_store` answers locally
  (JSON or XML `REPLY/SEND` + `PROLOG_FREQ`, `:636-675`). Otherwise it replies with a
  base `<REPLY><RESPONSE>SEND</RESPONSE></REPLY>` (`:679-684`), optionally stores the
  XML as `<local_store>/<deviceid>.xml` (`:696-717`), and forwards to server targets via
  `GLPI::Agent::HTTP::Client::OCS` wrapping the body in
  `GLPI::Agent::HTTP::Server::Proxy::Message` (`:721-758`); for `PROLOG` the first
  server's answer is used verbatim (`:745-757`).
- `_request_pending_update()` (`:766-819`): the parent-side poller — sends a
  `GET` with `requestid` and `pending => "pass"` to each server target to learn the
  final status of a pending request; `ok` expires it, `pending` reschedules after the
  given expiration, anything else retries after 60 s.
- `proxy_error()` (`:821-828`): sends a bare status line via
  `$client->send_status_line($rc, $error)` — note the *reason phrase is the error
  string* (e.g. `403 LIMITED-PROXY`, `404 PROXY-LOOP-DETECTED`); the legacy tests
  assert on these exact phrases.

**SecondaryProxy** (70 lines) — a thin subclass of `Proxy` (`SecondaryProxy.pm:6`) with
its own log prefix (`:10`) and config file `proxy2-server-plugin.cfg` (`:14-16`), so a
second (optionally SSL, different-port) proxy can run alongside the first
(`:21-33` POD).

`Proxy/Message.pm` (21 lines) is a raw-content wrapper; `Proxy/Reply.pm` (26 lines)
wraps a server reply into `<REPLY>...</REPLY>` XML via `GLPI::Agent::XML`
(`Proxy/Reply.pm:23`).

## Cross-area dependencies (name and move on)

- `GLPI::Agent::Tools::Network::compile()` / `isPartOf()` — IP/net parsing and
  membership (`Tools/Network.pm:236`, `:249`; uses `Net::IP`, expands IPv4 to IPv6,
  `:230-233`); tools-common area.
- `GLPI::Agent::Event` — built from `/now?task=...` query strings and added to a target
  when `$event->httpd_support` is true (`Server.pm:448` area); core area.
- `GLPI::Agent::Target::Listener` — session store (`session()`, `sessions()`,
  `authorized()`, `clean_session()`, `keep_sessions()`, `inventory_xml()`); core area.
- `GLPI::Agent::Task::Inventory` — the inventory run itself, invoked inline by the
  Inventory plugin (`Inventory.pm:168-179`); task area.
- Agent API: `getTargets()`, `getStatus()`, `fork(name)`/`fork_exit()`, `forked(name)`,
  `forked_process_event()`, `register_events_cb()`, `agentid`, `deviceid`, `config`,
  `datadir` — core/Daemon area (`Daemon.pm:486`, `596-621`, `840-880`).
- `GLPI::Agent::Config::loadFromFile()` — config loading, core area.
- `GLPI::Agent::HTTP::Client::uncompress()`, `GLPI::Agent::HTTP::Client::GLPI`,
  `GLPI::Agent::HTTP::Client::OCS` — the forward path of the Proxy plugin; http-client
  area.
- `GLPI::Agent::Protocol::Message` / `Protocol::Answer` (JSON protocol),
  `GLPI::Agent::XML` (legacy XML), `GLPI::Agent::Tools::UUID` — protocol area.
- Target `getDirectory()` / `<storage>/deploy/fileparts/shared/` for the `/deploy`
  route (`Server.pm:402` area); core area.

## External commands and system facilities

- **`gzip`** is invoked via a temp file: `gzip -c <file>` with all output lines read
  back (`Inventory.pm:208-211`); availability probed with `canRun('gzip')`
  (`Inventory.pm:198`). This is the only external command in the area.
- `Text::Template` renders `htmldir/index.tpl` and `now.tpl`
  (`Server.pm:305`, `:448` area). The templates contain **embedded Perl code**
  (`$OUT .=`, `foreach`, ternaries — `legacy/share/html/index.tpl:12-29`), not just
  variable substitution. Static assets live beside them:
  `legacy/share/html/{site.css,logo.png,favicon.ico}`; the daemon passes
  `htmldir = <datadir>/html` (`Daemon.pm:859`).
- Sockets: `HTTP::Daemon`, `IO::Poll`, `Socket::inet_ntop`/`inet_ntoa`,
  `IO::Socket::SSL` (optional).
- `Digest::SHA` (sha512 for `/deploy` verification), `Compress::Zlib`, `MIME::Base64`,
  `URI`, `URI::Escape`, `Net::IP`, `File::Temp`, `File::Glob` (full list in the
  inventory file).

## Compatibility surface (must be preserved)

- Default port 62354 and the `httpd-ip` / `httpd-port` / `httpd-trust` / `no-httpd`
  config keys (`Daemon.pm:845-863`).
- Fixed routes: `/`, `/status`, `/now[/*]` (including the `Access-Control-Request-Method`
  → 204 CORS preflight behaviour and Origin-vs-target-authority CORS checks,
  `Server.pm:448` area), `/deploy/getFile/./../<name>`, `/logo.png`, `/site.css`,
  `/favicon.ico`, plus per-plugin paths (`/proxy/glpi`, `/proxy/apiversion`,
  `/inventory/session|get|apiversion`, `/test/...`).
- The *exact* response bodies/headers a GLPI server or a proxying agent sees: 202
  `ACCEPTED` JSON pending answers with `GLPI-Request-ID` echo (`Proxy.pm:516-527`),
  bare status lines with error phrases as reason text (`Proxy.pm:821-828`), the
  `X-Auth-Nonce`/`X-Request-ID`/`X-Auth-Payload` inventory session dance
  (`Inventory.pm:103-153`), Basic-Auth 401 `WWW-Authenticate` shape
  (`BasicAuthentication.pm:86-94`), keep-alive on 200/204/401 with the 8-request cap
  (`Server.pm:234`, `28`).
- 403/429 sent *before* the TLS handshake for untrusted/rate-limited clients
  (`Server.pm:851`) — a deliberate ordering the server relies on.

## Tests to port

- `legacy/t/agent/http/server.t` (195 lines, 21 assertions): server instantiation with
  and without `trust`; `_isTrusted()` against hosts, CIDR ranges and hostnames (with
  `compile()` mocked to simulate name resolution and cache expiry, `:131-153`); the
  server actually answering a real `GET` on the default port and on a chosen port
  (fork + `LWP::UserAgent`, `:56-64`, `174-182`); and surviving an `ALARM` signal in the
  child (`:184-195`). Skipped on Windows under GitHub Actions (`:23-24`).
- `legacy/t/agent/http/server/proxy.t` (471 lines, 58 assertions): the full Proxy
  contract with forked-process API and both outbound clients (`GLPI::Agent::HTTP::Client::GLPI`
  and `::OCS`) mocked (`:48-77`): URL matching, method support, `GLPI-Request-ID`
  validation, `GLPI-Proxy-ID` loop/limit errors, every error path with its exact status
  line and phrase (`check_error`, `:157-179`), local-store save/fail paths including
  read-only directories (`:317-332`, `:444-453`), legacy XML `PROLOG`/`INVENTORY`
  forwarding, JSON-protocol `contact`/`inventory` with 202 pending, and the
  `PROXYREQ,...` parent events including timing and final-answer payloads
  (`:461-471`).

## Porting recommendations (Rust)

**HTTP stack: a thin, purpose-built HTTP/1.1 layer, not a framework.** The port must
preserve hand-rolled behaviours no off-the-shelf server gives: sending 403/429
*before* the TLS handshake (`Server.pm:851`), a custom keep-alive policy limited to
200/204/401 with a per-connection counter of 8 (`Server.pm:234`, `28`), bare status
lines with error text as the reason phrase (`Proxy.pm:824`), and per-plugin listener
sockets with plugin-scoped routing. Frameworks (`axum`, `actix-web`, `hyper`-based)
own the accept loop and response shape and make these oddities fight the design;
a blocking library (`tiny_http`) loses the select/poll-style multiplexing the plugin
`timer_event`/SSL-upgrade model needs. A minimal HTTP/1.1 parser (request line,
headers, chunked/body by `Content-Length`) over `std::net` with a select/poll loop —
or over `tokio` if the rest of the port goes async — is a few hundred lines and keeps
full control. This is the main design decision for the area.

**Concurrency: threads + channels, not forks.** `fork`/`fork_exit` per proxy request
(`Proxy.pm:247`) plus `forked_process_event`/`events_cb` (`Proxy.pm:524`, `113`) map
naturally to one worker thread per request (bounded by `max_proxy_threads`) and
`std::sync::mpsc` or `crossbeam` channels for the `PROXYREQ` status/timing/DELETE
messages; the parent-side poller (`events_cb` no-event branch, `:116-154`) becomes a
periodic tick in the event loop.

**Suggested crate choices** (names flagged under Open questions where maintenance
status could not be verified offline):

| Perl dependency | Rust candidate | Notes |
|---|---|---|
| `HTTP::Daemon`, `IO::Poll` | hand-rolled on `std::net` (+ `mio` if async) | see above |
| `IO::Socket::SSL` | `rustls` or `openssl` crate | single TLS context reused per listener (`SSL.pm:93-98`, `156`); `rustls` avoids native OpenSSL builds on three OSes |
| `Net::IP` | `ipnet` | CIDR membership + IPv4/IPv6; wrap the `compile()`/`isPartOf()` semantics |
| `Compress::Zlib`, `gzip` external command | `flate2` | drop the temp-file `gzip -c` call entirely (`Inventory.pm:208-211`) |
| `Digest::SHA` | `sha2` | sha512 for `/deploy` file verification |
| `MIME::Base64` | `base64` | Basic-Auth; switch to a timing-safe compare (the Perl code does plain equality, `BasicAuthentication.pm:103-113`) |
| `URI` | `url` / `uri` | target host resolution for the trust cache |
| `Text::Template` | a tiny hand-rolled renderer | templates embed Perl logic (`index.tpl:12-29`); port the *logic* into Rust and keep the templates as data where feasible — see Open questions |
| request id random hex (`rand`, `Proxy.pm:509`) | `rand` | 4 random bytes, uppercase hex |

No C++ is indicated anywhere in this area: every platform capability used
(listening sockets, TLS, compression, hashing) has a credible Rust path.

**Port the tests first, in order.** `proxy.t` is a black-box contract suite: with the
fork API and outbound clients mocked it exercises the whole proxy state machine, so a
Rust port of the Proxy plugin with injectable "forwarder" and "event sink" traits can
run it essentially unchanged. `server.t` covers trust-cache semantics and live
listening; the fork-and-`LWP` parts become spawn-a-thread-and-send-a-raw-socket-GET.

**Ordering risk.** The fork-parent state (`$self->{answer}`, `{reqtimeout}`,
`{_proxyreq_timing}`) is mutated from both the parent poller and forked children
communicating only through `forked_process_event` strings. In Rust the channel
boundary is cleaner, but the *protocol strings* themselves (`PROXYREQ,<name>,<reqkey>,<json|timing|DELETE>`)
are worth keeping as the internal message format initially, since `events_cb`
parsing (`Proxy.pm:156-160`) and the test regexes (`proxy.t:461-471`) already pin
them down.

## Open questions

1. The templates (`legacy/share/html/index.tpl`, `now.tpl`, `inventory.tpl`) embed
   Perl code rather than plain substitutions. Should the Rust port render them with a
   real template engine (e.g. `tera` or `askama`, names unverified offline) or
   reimplement the page generation in Rust keeping the HTML output byte-compatible?
   The embedded interface is a compatibility contract, but the *visual* contract is
   what matters; byte-compat would be the conservative default.
2. Production `htmldir` is `<datadir>/html` (`Daemon.pm:859`) while the repo ships
   `legacy/share/html/` — how the files are installed/copied into `datadir` was not
   established here; the plan must keep the same source-of-truth for
   `index.tpl`, `now.tpl`, `site.css`, `logo.png`, `favicon.ico`.
3. Crate availability/maintenance could not be verified offline (`ipnet`, `rustls`
   vs `openssl`, `flate2`, `sha2`, `base64`, `url`/`uri`, `mio`): confirm at planning
   time.
4. `handleRequests()` processes one accepted connection per call from the daemon loop
   (`Server.pm:791`); whether the Rust port keeps that "one accept per tick" pacing or
   drains the backlog is a small behaviour question — the legacy behaviour bounds
   how quickly a burst is served.
5. The SSL "no shutdown until last close" flag (`SSL.pm:151-177`) exists to support
   the parent-keeps-socket / child-uses-socket split. With threads instead of forks the
   socket is shared directly and the flag disappears — grep confirms the only consumers
   of `no_ssl_shutdown`/`_ssl_no_shutdown` are `SSL.pm` itself and `Proxy.pm:245`,
   `:298`.
6. Basic-Auth credentials and the inventory `token` are compared with plain string
   equality. The port should use constant-time comparison (a hardening fix, not a
   behaviour change); flag for the plan so it is recorded as a deliberate deviation.
