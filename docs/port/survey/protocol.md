# Area survey: `protocol`

Scope (from `docs/port/inventory/protocol.md`): the server protocol and the
inventory document – the JSON message classes, the XML message layer (OCS
wire format), the HTTP clients (GLPI, OCS, Fusion), HTTPS/CA handling, and the
`GLPI::Agent::Inventory` data structure. 18 files, ~4 735 lines, 20 Perl tests.

**Recommendation up front:** everything in this area ports cleanly to Rust. No
C++ is proposed; see the decision table in "Rust crate choices".

## Files

| File | Lines | Role |
|---|---|---|
| `legacy/lib/GLPI/Agent/Protocol/Message.pm` | 228 | JSON message base class |
| `legacy/lib/GLPI/Agent/Protocol/Answer.pm` | 130 | Server answer message (JSON) |
| `legacy/lib/GLPI/Agent/Protocol/Contact.pm` | 79 | CONTACT handshake message |
| `legacy/lib/GLPI/Agent/Protocol/GetParams.pm` | 75 | GET_PARAMS message (SNMP credentials) |
| `legacy/lib/GLPI/Agent/Protocol/Inventory.pm` | 593 | INVENTORY message + JSON normalization |
| `legacy/lib/GLPI/Agent/Inventory.pm` | 1078 | Inventory document builder |
| `legacy/lib/GLPI/Agent/Inventory/DatabaseService.pm` | 147 | Database-service entry object |
| `legacy/lib/GLPI/Agent/HTTP/Client.pm` | 865 | Core LWP-based HTTP client |
| `legacy/lib/GLPI/Agent/HTTP/Client/GLPI.pm` | 210 | GLPI JSON protocol client |
| `legacy/lib/GLPI/Agent/HTTP/Client/OCS.pm` | 164 | Legacy OCS XML protocol client |
| `legacy/lib/GLPI/Agent/HTTP/Client/Fusion.pm` | 172 | Fusion protocol client (deploy/collect/ESX) |
| `legacy/lib/GLPI/Agent/HTTP/Protocol/https.pm` | 54 | Custom LWP https handler (LWP < 6) |
| `legacy/lib/GLPI/Agent/HTTP/Session.pm` | 265 | Abstract HTTP session (nonce/token store) |
| `legacy/lib/GLPI/Agent/XML.pm` | 435 | XML::LibXML wrapper (build/dump as hash) |
| `legacy/lib/GLPI/Agent/XML/Query.pm` | 63 | OCS request wrapper |
| `legacy/lib/GLPI/Agent/XML/Query/Inventory.pm` | 48 | OCS INVENTORY request |
| `legacy/lib/GLPI/Agent/XML/Query/Prolog.pm` | 43 | OCS PROLOG request |
| `legacy/lib/GLPI/Agent/XML/Response.pm` | 86 | OCS REPLY parser |

## 1. JSON message layer

### 1.1 `Protocol/Message.pm` – base class

- `converted()` returns `_convert($self->{_message})`; `_convert` recursively
  lower-cases every hash key (`legacy/lib/GLPI/Agent/Protocol/Message.pm:45-52`,
  `:60-63`). This is the single rule that turns OCS-style upper-case sections
  (`BIOS`, `HARDWARE`) into the lower-case JSON GLPI expects.
- `getRawContent()` encodes the raw (upper-case) message with a plain
  `Cpanel::JSON::XS` encoder – compact, insertion order
  (`Message.pm:66-71`).
- `getContent()` encodes the *converted* (lower-case) message with
  `utf8->canonical->indent->space_after` – pretty-printed, sorted keys, a
  space after each colon (`Message.pm:74-79`). This pretty output is what
  `--local … --json` and the wire payload look like; a port that changes
  formatting is still protocol-compatible (GLPI parses JSON) but the Perl tests
  compare decoded structures, not bytes (see "Tests").
- `set`/`get` enforce a per-subclass `supported_params` whitelist
  (`Message.pm:82-90`).
- `expiration` accepts `N[dshm]` strings, defaults the unit to hours, and
  stores seconds (`Message.pm:138-156`).
- `is_valid_message` requires a non-empty `status` (`Message.pm:170-174`).
- Booleans in the payload are `Cpanel::JSON::XS` true/false objects, so they
  serialize as JSON `true`/`false`.

### 1.2 `Protocol/Answer.pm`

Subclass of Message with `supported_params = [status, expiration]`
(`Answer.pm:13-16`). Stores transport metadata as private fields
`_http_code` (default 200), `_http_status` (default "OK"), `_agentid`,
`_proxyids` (`Answer.pm:20-32`). `error($text)` sets `status=error`,
`message=$text` and deletes `expiration` (`Answer.pm:34-42`).

### 1.3 `Protocol/Contact.pm`

`supported_params = [deviceid installed-tasks enabled-tasks httpd-plugins
httpd-port tag tasks]` (`Contact.pm:13-16`). If the message has no `status`
(i.e. it is an agent-originated request, not a server answer) it adds
`action=contact`, `name="<PROVIDER>-Agent"`, `version=<VERSION>`
(`Contact.pm:20-26`). A valid server answer needs a `status` **and**
`expiration > 0` (`Contact.pm:31-40`).

### 1.4 `Protocol/GetParams.pm`

`supported_params = [params_id use deviceid]` (`GetParams.pm:13-16`); request
form adds `action=get_params`, `name`, `version` (`GetParams.pm:20-26`). A
server answer is valid if `status` is "error" or contains a `credentials`
array (`GetParams.pm:31-41`). Used to fetch SNMP credentials from the server
(`legacy/lib/GLPI/Agent/Task/Inventory/Generic/Databases.pm:38-44`).

### 1.5 `Protocol/Inventory.pm` – the normalizer

This is the largest protocol concern: it reshapes the raw OCS-style inventory
hash into the JSON schema GLPI validates server-side.

- Message fields: `supported_params = [deviceid action content itemtype
  partial]`, default `action=inventory` (`Inventory.pm:160-174`); `itemtype`
  defaults to "Computer" on the document side
  (`legacy/lib/GLPI/Agent/Inventory.pm:201-202`).
- A `%normalize` table maps each section to typed field lists
  (`Inventory.pm:21-158`): `required`, `integer`, `string`, `boolean`,
  `lowercase`, `uppercase`, `date`, `datetime`, `dateordatetime`, and
  `pattern` (case-insensitive regex, e.g. VIRTUALMACHINES
  `STATUS => ^(running|blocked|idle|paused|shutdown|crashed|dying|off)$`,
  `Inventory.pm:141-145`). Sections include ACCESSLOG, ANTIVIRUS, BATTERIES,
  BIOS, CPUS, DATABASES_SERVICES (+ `/DATABASES` sub-section, key syntax
  `"PARENT/CHILD"`, `Inventory.pm:47-52`), DRIVES, ENVS, FIREWALLS, HARDWARE,
  LOCAL_GROUPS, LOCAL_USERS, PHYSICAL_VOLUMES, VOLUME_GROUPS,
  LOGICAL_VOLUMES, MEMORIES, MONITORS, NETWORKS, OPERATINGSYSTEM (+
  `/TIMEZONE`), PORTS, PRINTERS, PROCESSES, REMOTE_MGMT, SLOTS, SOFTWARES,
  STORAGES, VIDEOS, VIRTUALMACHINES, LICENSEINFOS, POWERSUPPLIES,
  VERSIONPROVIDER.
- `normalize($server_version)` (`Inventory.pm:218-322`):
  - adapts the table to the server version (`_setupStandardization`,
    `Inventory.pm:184-216`): default 10.0.0; `dev` suffix warns the inventory
    may be rejected and to update the server's `inventory.schema.json`
    (`Inventory.pm:196-203`); GLPI 10.0.0-beta keeps `MEMORIES.REMOVABLE` a
    string instead of a boolean (`Inventory.pm:204-215`).
  - applies each type rule via `_norm` (`Inventory.pm:377-435`): `integer`
    converts when the value starts with digits, else deletes; `string` stringifies;
    `boolean` converts to JSON true/false; `lowercase`/`uppercase` case-map;
    `date`/`datetime`/`dateordatetime` canonicalize or delete the value.
    `pattern` deletes non-matching values (`Inventory.pm:381-388`).
  - `required` is applied *after* the other rules (`Inventory.pm:240-301`);
    entries missing required values are dropped from their array (or the whole
    section removed), with a debug log line naming the missing fields
    (`Inventory.pm:267-299`).
  - recursively deletes any `undef` value afterwards
    (`_recursive_not_defined_cleanup`, `Inventory.pm:305-306`, `:358-375`).
  - coerces top-level `partial` to boolean (`Inventory.pm:309`), and lifts
    `ACCOUNTINFO[TAG]` out of content into the message root as `tag`
    (`Inventory.pm:311-318`).
  - finally `_transform` renames legacy properties (`Inventory.pm:499-558`):
    LOCAL_GROUPS `MEMBER`→`MEMBERS`; SOFTWARES `INSTALLDATE`→`INSTALL_DATE`;
    STORAGES `SERIALNUMBER`→`SERIAL`; `FIREWALL`→`FIREWALLS`; NETWORKS
    `MACADDR`→`MAC`; deletes LICENSEINFOS `OEM`, VIDEOS `PCIID`, and the whole
    `RUDDER` and `REGISTRY` sections.
- Date canonicalizers (`Inventory.pm:437-497`): `_ymd` validates via
  `DateTime->new` and, on failure, retries with day/month swapped
  (`Inventory.pm:453-463`). `_canonicalDate` accepts `dd/mm/yyyy` or
  `yyyy-mm-dd` (`:468-474`); `_canonicalDatetime` accepts `dd/mm/yyyy`
  (→ `yyyy-mm-dd 00:00:00`) or `yyyy-mm-dd hh:mm` (→ padded to
  `hh:mm:00`) (`:476-488`); `_canonicalDateordatetime` inverts day/month for
  `BDATE` specifically (`:422`, `:490-497`).
- `converted()` merges `mergeContent` data (the "additional-content" option):
  arrays append, hashes leaf-merge, type mismatches skipped with a debug log
  (`Inventory.pm:324-356`; `mergeContent` setter at `:176-182`).
- `DateTime` is the only CPAN dependency here besides JSON/Tools
  (`Inventory.pm:8-12`).

## 2. Inventory document: `GLPI::Agent::Inventory`

- Content model: a hash of sections; constructor seeds
  `HARDWARE.VMSYSTEM=Physical` and `VERSIONCLIENT` from `$GLPI::Agent::AGENT_STRING`
  (`legacy/lib/GLPI/Agent/Inventory.pm:200-210`). A `%fields` whitelist defines
  the allowed fields per section (starts at `Inventory.pm:20`, e.g. BIOS,
  HARDWARE, OPERATINGSYSTEM …); `%checks` attaches regex/`not_since` guards to
  some fields (`Inventory.pm:413-431` area – `addEntry` drops unknown fields,
  drops `undef` values, sanitizes strings, and applies the checks).
- `addEntry(section, entry)` appends to array sections
  (`Inventory.pm:395-431`; behaviour pinned by `t/agent/inventory.t:45-115`).
- `setTag($tag)` writes `ACCOUNTINFO = [{KEYNAME=>"TAG", KEYVALUE=>$tag}]`
  (`Inventory.pm:611-621`).
- Checksums: `_checksum` is a recursive SHA-256 over the content with sorted
  keys (`Inventory.pm:627-639`); `BIOS` and `HARDWARE` are always kept,
  `ACCESSLOG` and `VERSIONPROVIDER` are excluded from change checks
  (`Inventory.pm:623-625`). Used server-side to detect which sections changed
  (POD at `Inventory.pm:1063-1066`).
- `save($path)` (`Inventory.pm:890-966`): formats `json|xml|html`, default
  json with a warning otherwise (`:895-902`); `-` writes to STDOUT
  (`:904-905`); a directory becomes `<dir>/<deviceid>.<format>` (`:906-907`);
  on MSWin32 it opens files through `Win32::Unicode::File` (`:913-915`);
  JSON via `getContent()->getContent()` (`:925-928`); XML via
  `GLPI::Agent::XML->write({REQUEST=>{CONTENT, DEVICEID, QUERY=>"INVENTORY"}})`
  (`:930-940`); HTML via a `Text::Template` file
  `<datadir>/html/inventory.tpl` with vars version/deviceid/data/fields
  (`:942-958`).
- State management: last-state JSON persisted per remote
  (`last_state_file`, `Inventory.pm:217-218`, save path `:800-809`) and old
  `last_remote_state-*.json` files expired after 30 days, at most once per
  hour (`canCleanupOldRemoteStateFile`, `:811-839`).
- `credentials(@defs)` parses `key:value,key:"quoted value"` strings into
  hashes with an implicit `params_id` index (`Inventory.pm:841-888`).
- `DatabaseService.pm` is a plain entry object: date strings are only accepted
  in `yyyy-mm-dd hh:mm:ss` form (`:26-31`, `:76-83`); `entry()` upper-cases
  keys and appends a `DATABASES` array (`:38-60`).

## 3. XML layer (OCS wire format)

- `XML.pm` wraps `XML::LibXML`, loaded lazily (`XML.pm:56-73`) with parser
  options `load_ext_dtd=0, no_network=1, no_blanks=1, recover=2` – note
  *recover*, so malformed server XML is parsed best-effort rather than
  rejected (`XML.pm:66-72`).
- **Build** (`_build_xml`/`write`, `XML.pm:168-276`): hash-tree → document.
  Hash keys starting with `-` become *attributes* (`XML.pm:208-209`); a
  configurable text-node key defaults to `#text` (`:204`); array values become
  repeated sibling elements (`:218-232`); keys are emitted in *sorted* order
  (`:201`) unless a `first_out` list is given (`:196-199`); root must be a
  single-key hash (`:174-190`); `no_xml_decl` skips the XML declaration
  (`:267-273`); `xml_format` (LibXML formatting) defaults to 1 (`:275`).
  UTF-8 encoding of text nodes (`_encode`, `:162-166`).
- **Parse** (`dump_as_hash`, `XML.pm:292-387`): document → hash-tree with
  `force_array` (names that must always be arrays), `attr_prefix` (default
  `"-"`, i.e. attributes land in the hash as `-ATTR` keys), `skip_attr`,
  plist mode, text-node key (default `#text`). Text nodes are `chomp`ed and
  whitespace-only nodes become empty strings (`:377-381`).
- A Win32 thread-binding indirection exists but is disabled
  (`$need_dedicated_thread = 0`, `XML.pm:13-20`; machinery at `:389-433`) –
  no action needed for the port.
- `XML::Query` upper-cases all parameter keys and serializes
  `REQUEST => {…}` (`XML/Query.pm:11-18`, `:22-26`). `Inventory` requires
  `content`, sends `QUERY=INVENTORY` (`XML/Query/Inventory.pm:11-16`);
  `Prolog` requires `deviceid`, sends `QUERY=PROLOG` with a fixed
  `token=12345678` (`XML/Query/Prolog.pm:11-16`).
- `XML::Response` parses server replies with
  `force_array=[OPTION PARAM MODEL AUTHENTICATION RANGEIP DEVICE GET WALK]`,
  `attr_prefix=''` (attributes merged into normal keys), `text_node_key='content'`,
  and dies unless the root is `REPLY` (`XML/Response.pm:11-22`). Accessors:
  `getContent`, `getOptionsInfoByName` (`:33-47`).

## 4. Core HTTP client (`HTTP/Client.pm`)

Built on `LWP::UserAgent` + `IO::Socket::SSL`. Config keys read from
`agent.cfg` (`Client.pm:45-83`): `ca-cert-file` (:45), `no-ssl-check` (:67),
`no-compression` (:68), `ssl-fingerprint` (:73), `ssl-keystore` (:74),
`timeout` default **180 s** (`:83`), plus `proxy`, `user`, `password`
(passed to the LWP agent).

- **Compression** (`Client.pm:110-115`, `:749-815`): priority zlib
  (`Compress::Zlib`) → external `gzip`/`gzip -dc` via temp files → none.
  Content types on the wire: `application/x-compress-zlib`,
  `application/x-compress-gzip`, `application/json`. `uncompress` also
  auto-detects json/xml/plaintext bodies (`:749-783`). The external-`gzip`
  path is a fallback for boxes without the zlib module; the port should not
  need it (see "Open questions").
- **401 handling** (`Client.pm:289-345`): with a `WWW-Authenticate: Basic`
  realm, retry with `user`/`password` credentials; with no
  `www-authenticate` header, retry as `Authorization: Bearer` (the OAuth2
  token from below). Fingerprint-mismatch errors print a hint to set
  `ssl-fingerprint` and disable `no-ssl-check` (`Client.pm:231`).
- **Error bodies** (`Client.pm:349-401`): first parsed as JSON
  (`status=error` → `message`), then as XML via `GLPI::Agent::XML` looking for
  `REPLY/ERROR`.
- **OAuth2** (`Client.pm:435-475`): client-credentials grant; token cached in
  a package global keyed by the URL sans query; token endpoint derived from
  the task URL by stripping `front/inventory.php` or
  `(marketplace|plugins)…` and appending `api.php/token`; POST
  `grant_type=client_credentials&scope=inventory`.
- **Timeouts**: per-request LWP timeouts, plus `alarm()`-based hard timeouts
  around blocking calls, especially under MSWin32 where https could hang
  (`Client.pm:187-203`, `:259-268`, `:323-332`; restored at `:421-422`).
- **SSL debug**: `Net::SSLeay::trace = 3` when the logger is Stderr with
  debug ≥ 2 (`Client.pm:582-587`).
- **LWP < 6 fallback**: registers the custom
  `GLPI::Agent::HTTP::Protocol::https` via `LWP::Protocol::implementor`
  (`Client.pm:608-634`).
- **CA store** (`Client.pm:640-738`): on Darwin, exports system certs with
  `security find-certificate -a -p` (adding
  `/System/Library/Keychains/SystemRootCertificates.keychain` for
  `--ssl-keystore=system-ssl-ca`), parses them with
  `IO::Socket::SSL::Utils::PEM_file2certs`, and falls back to `Mozilla::CA`;
  result cached 1 h (`CA_STORE_CACHE_EXPIRATION = 3600`). On MSWin32, CAs
  come from `GLPI::Agent::Tools::Win32::KeyStore` (cross-area: tools-win32).
  `ssl-cert-file`/`ssl-key-file` set client certificates.

## 5. Protocol clients

### 5.1 GLPI (`HTTP/Client/GLPI.pm`)

- Default headers: `Pragma: no-cache`, `GLPI-Agent-ID` (UUID string),
  `GLPI-Proxy-ID` (when acting as proxy), `GLPI-Request-ID` (8-hex; random
  when debug) (`GLPI.pm:28-48`). UUID helpers come from
  `GLPI::Agent::Tools::UUID` (cross-area: tools-common).
- `send()`: retries once when the status line matches `/read timeout/`
  (`GLPI.pm:159-171` area); an `answer` with `status=pending` makes the client
  `sleep($answer->expiration)` and re-send as a **GET** carrying the same
  `GLPI-Request-ID`, up to 12 times; `pending => "pass"` suppresses this
  (`GLPI.pm:159-171`).
- Server-side validation hints: a JSON-schema style error triggers an
  "inventory.schema.json" message (`GLPI.pm:148-150`); "Inventory is
  disabled" produces a warning (`GLPI.pm:128-131`).

### 5.2 OCS (`HTTP/Client/OCS.pm`)

- Legacy XML protocol. Sends `Content-type: application/xml` when
  compression is off (`OCS.pm:25-26`); always sends `GLPI-Agent-ID` so server
  plugins can detect the GLPI agent (`OCS.pm:28-34`).
- Responses are parsed as `GLPI::Agent::XML::Response`; if the body is JSON
  (`/^\{.*\}$/s`) it falls back to `GLPI::Agent::Protocol::Contact`
  (`OCS.pm:91-112`) – a GLPI server answering the OCS handshake with JSON.

### 5.3 Fusion (`HTTP/Client/Fusion.pm`)

- Used by the Deploy, ESX and Collect tasks
  (`Task/Deploy.pm:456`, `Task/ESX.pm:173`, `Task/Collect.pm:66` – cross-area:
  tasks).
- Constructor forces `no_compress=1` and creates an `HTTP::Cookies` jar
  (`Fusion.pm:22-27`).
- `send(url, args, method)` (`Fusion.pm:47-138`): *all* arguments are
  URL-escaped; GET puts everything in the query string; POST puts
  `action`, `uuid`, `method=POST` in the query string and the rest in a
  `application/x-www-form-urlencoded` body with a `Referer` header
  (`:57-99`). GET values longer than 1 500 escaped characters are truncated
  from the front and prefixed with `…` (`:37-41`, `:39-40`). Cookies are
  attached on POST (`:98`) and harvested from every successful response
  (`:105`). The response body is `decode_json`ed; decode failures log a
  120-char sanitized preview (`:114-137`). Returns the decoded Perl
  structure.

## 6. HTTPS helper

`HTTP/Protocol/https.pm` is a `LWP::Protocol::https` subclass for LWP < 6:
`import()` installs `IO::Socket::SSL` context defaults
(`ca_file`, `ca_path`, `ssl_cert_file`, `ssl_key_file`, `ssl_ca`,
`ssl_fingerprint` on IO::Socket::SSL ≥ 1.967) (`https.pm:9-24`);
`_extra_sock_opts` chooses `SSL_verify_mode` per request (`:27-31`). In Rust
this whole file disappears into rustls configuration.

## 7. Session (`HTTP/Session.pm`)

Abstract store for HTTP sessions (used by the embedded server's
`Target/Listener.pm:75,141` – cross-area: server).

- `new`: `timer = [time, timeout || 600]` (`Session.pm:18`); random `sid` =
  four 16-bit groups of hex when none given
  (`Session.pm:26-27`); constructor `_`-prefixed params become stored datas
  (`:30-33`).
- `expired()` compares the timer against `time` (`:56-61`).
- `nonce()`: base64 SHA-1 of 32 random bytes, generated lazily
  (`:63-84`).
- `authorized(token, payload)`: base64 SHA-256 of `nonce.'++'.token` compared
  to `payload` (`:86-101`).
- KV store `set`/`get`/`delete` that refresh the timer on every call
  (`:120-151`); in-memory-only `keep`/`kept`/`forget` excluded from
  `dump()` (`:103-118`, `:153-175`). `info()` renders
  `sid ; … ; expiration on <localtime>` (`:38-49`).
- Note the deliberately weak PRNG (`rand`) for nonce/sid – see Open
  questions before "improving" this with a CSPRNG.

## 8. Tests (20 in this area)

HTTP client (12): `t/agent/http/server.t`, `http/client/instanciation.t`,
`http/client/ssl.t`, `http/client/ocs/compression.t`,
`http/client/ocs/response.t`, `http/client/connection.t`,
`http/client/glpi/protocol/inventory.t`, `http/client/glpi/protocol/contact.t`,
`http/client/glpi/protocol/message.t`, `http/client/fusion/response.t`,
`http/server/cors-headers.t`, `http/server/proxy.t`.
(The three `http/server/*` tests exercise the embedded HTTP server surface of
the client area – CORS headers and proxy pass-through; their expectations
belong to this area's contract even if the server lives in another area.)

XML (6): `t/agent/xml.t`, `xml/query/prolog.t`, `xml/query/simpleMessage.t`,
`xml/query/inventory.t`, `xml/netinventory.t`, `xml/response.t`.
Other (2): `t/agent/inventory.t`, `t/agent/snmp/live.t`.

Expectations already sampled (these are the porting contracts):

- `glpi/protocol/inventory.t`: normalization cases – sections/keys come out
  lower-case; `BDATE "25/06/2021"` → `"2021-06-25"`; `undef` ASSETTAG
  dropped; `ANTIVIRUS.ENABLED "1"` → JSON `true`;
  `EXPIRATION "2021-06-25 17:12:33"` → date `"2021-06-25"`
  (`t/agent/http/client/glpi/protocol/inventory.t:26-118`).
- `ocs/compression.t`: zlib and gzip round-trips through
  `compress`/`uncompress` with the two `x-compress-*` content types; the gzip
  test is skipped on Windows (external-binary fallback)
  (`t/agent/http/client/ocs/compression.t:15-35`).
- `xml/response.t`: `REPLY` with repeated `OPTION`/`PARAM` arrays, attributes
  merged as plain keys (e.g. `REGTREE`, `REGKEY`), text content under the
  `content` key (`t/agent/xml/response.t:14-45`).
- `inventory.t`: initial content is exactly
  `HARDWARE{VMSYSTEM=Physical} + VERSIONCLIENT=$AGENT_STRING`; unknown
  sections rejected; `addEntry` appends; `undef` field values dropped from
  the entry but the entry kept (`t/agent/inventory.t:34-115`).

Fixtures live under `legacy/resources/` and are reused in place per the
compatibility contract.

## 9. Compatibility contract (what the wire sees)

1. **GLPI JSON**: `action` (`inventory`, `contact`, `get_params`),
   `deviceid`, `itemtype`, `content` (lower-cased, normalized per §1.5),
   optional `tag`, `partial`; pending flow with `GLPI-Request-ID` GET retries
   (12 × `expiration` seconds); `GLPI-Agent-ID`/`GLPI-Proxy-ID`/`Pragma`
   headers; compression types `application/x-compress-{zlib,gzip}`.
2. **OCS XML**: `REQUEST/QUERY/DEVICEID[/TOKEN]` requests, `REPLY` responses,
   `OPTION`/`PARAM` option blocks; Contact fallback when a GLPI server answers
   in JSON.
3. **Fusion**: URL-escaped GET/POST form with `…`-truncation of long GET
   values, cookie persistence per connection.
4. **Config keys**: `ca-cert-file`, `ca-cert-dir`, `ssl-cert-file`,
   `ssl-key-file`, `no-ssl-check`, `no-compression`, `ssl-fingerprint`,
   `ssl-keystore`, `proxy`, `timeout`, `user`, `password`
   (`Client.pm:45-83`) – all must keep their names and meaning.
5. **Embedded interface sessions** (nonce/token scheme of §7) if the server
   area depends on them.
6. Local output: `--json` pretty JSON (utf8, canonical, indent, space_after –
   `Message.pm:79`), `--xml`, `--html`, `-` to stdout
   (`Inventory.pm:890-966`).

Out of scope for this area: AIX, HP-UX, Solaris and BSD code paths – there are
none in the protocol area itself (the platform splits are in tools-*).

## 10. Rust crate choices (all Rust; no C++)

| Concern | Perl today | Rust proposal | Notes |
|---|---|---|---|
| HTTP client | LWP::UserAgent + IO::Socket::SSL | `reqwest` (blocking) + `rustls` | Blocking fits the legacy per-request model; HTTP/1.1 only is sufficient |
| Platform CAs | `security find-certificate` / Win32 KeyStore / Mozilla::CA | `rustls-platform-verifier` | macOS keychain + Windows store via the platform API; see Open questions |
| Fingerprint pinning | IO::Socket::SSL `ssl_fingerprint` | custom `rustls` `ServerCertVerifier` (named API) | Compute the cert hash in the verifier and compare; see Open questions for the exact hash semantics |
| Insecure mode | `no-ssl-check` | rustls `dangerous_configuration` with an accepting verifier | Standard pattern |
| Client certs | `ssl-cert-file`/`ssl-key-file` | rustls `ClientConfig` + `rustls-pemfile` | |
| JSON | Cpanel::JSON::XS | `serde_json` + `serde` | `BTreeMap` for canonical (sorted) output; `to_string_pretty` ≈ indent/space_after |
| Compression | Compress::Zlib + external `gzip` | `flate2` (zlib and gzip in one crate) | Drops the external-`gzip` fallback entirely |
| XML | XML::LibXML | `quick-xml` | Event-based read/write is enough for the REQUEST/REPLY shapes; replicate `force_array`, `attr_prefix`, text-node key and chomp rules in a small adapter |
| SHA-1/SHA-256 | Digest::SHA | `sha1`, `sha2` | session nonce/authorized, inventory checksums |
| Dates | DateTime | `chrono` | includes the month/day swap validation |
| UUID | GLPI::Agent::Tools::UUID (cross-area) | `uuid` | headers `GLPI-Agent-ID`, `GLPI-Request-ID` |
| Cookies (Fusion) | HTTP::Cookies | `reqwest` `cookie_store` feature | |
| HTML template | Text::Template + `inventory.tpl` | Tera or a small custom substituter | only three variables (version, deviceid, data) |
| Random | `rand()` | `rand`/`getrandom` | keep semantics; see Open questions on nonce |
| Process/subprocess | external `gzip` | – | no subprocess needed in the port |

**C++ decision:** no component in this area needs C++. There is no
vendor-only SDK, no COM interface, and no mature C++ library whose binding
would beat the Rust crates above. (The `cc`/`cxx` machinery from `AGENTS.md`
stays unused for this area.) Cross-compiling Rust for all six target
triples is already required; adding C++ would buy nothing here.

### Port notes / risks

- **Key-case rule**: a single `_convert` lower-casing pass over the message
  tree is the load-bearing transform (`Message.pm:45-58`); do not "fix" it.
- **Normalization order** in `Protocol/Inventory.pm` is observable: type
  rules first, `required` last, then undef-cleanup, then `_transform`
  renames (`Inventory.pm:240-322`). The Perl test suite encodes the outcomes.
- **XML sorted-key output** (`XML.pm:201`) is part of the byte output for
  `--xml` and for OCS requests; `quick-xml` builds in whatever order you emit,
  so the adapter must sort (or apply `first_out`).
- **LWP retry semantics**: `read timeout` retry + 12× pending polling
  (`GLPI.pm:159-171`) must be reproduced exactly; it is what makes
  multi-part/deferred inventories work.
- **401 dual-path** (Basic retry vs Bearer retry, `Client.pm:289-345`) depends
  on the presence/absence of `WWW-Authenticate` – keep the branch as-is.
- The `alarm()`-based Windows timeout hack (`Client.pm:187-203`) is a
  symptom, not a feature: a Rust client with proper connection timeouts does
  not need it.

## 11. Open questions

1. **`ssl-fingerprint` semantics**: which hash/encoding does IO::Socket::SSL
   ≥ 1.967 expect (SHA-1 vs SHA-256 of the DER cert, hex vs colon-separated)?
   The port must match whatever operators put in `agent.cfg`.
2. **`rustls-platform-verifier`**: not verified here (no web access) that it
   covers macOS keychain roots *and* the Windows SchRoot store for our CI
   images; if not, fallback is `webpki-roots` + the legacy `security
   find-certificate` export on macOS (cheap to keep).
3. **External `gzip` fallback**: should the port keep a `gzip` subprocess
   path at all? Recommendation: no – `flate2` is always present. Needs
   sign-off because it drops one `agent.cfg`-observable code path
   (`no-compression` handling stays identical).
4. **Nonce/sid PRNG**: the Perl session nonce uses `rand()` (weak). Matching
   it exactly means deliberately weak randomness in Rust; a CSPRNG would
   change generated values but not the protocol. Which does the contract
   require? (Values are not compared across implementations, so a CSPRNG
   looks safe, but flagging it.)
5. **Fusion `…` truncation**: the 1 500-character limit is measured on the
   *escaped* value and the replaced prefix is a multibyte `…`
   (`Fusion.pm:39-40`). Confirm GLPI tolerates the unicode ellipsis in a
   `GET` query string as it does today (the port should copy the behaviour
   regardless).
6. **HTML inventory output** (`Inventory.pm:942-958`) depends on
   `Text::Template` semantics of `inventory.tpl`; how closely must the Rust
   rendering match (byte-for-byte, or just "a readable HTML file")?
7. **`http/server/*.t` ownership**: three of the twenty tests target the
   embedded HTTP server; confirm which area owns porting them, or whether
   this area ports the client side and the server area reuses the fixtures.
8. **OCS `PROLOG` fixed token** `12345678` (`XML/Query/Prolog.pm:15`):
   confirm it is truly hardcoded server-side and kept for compatibility.
