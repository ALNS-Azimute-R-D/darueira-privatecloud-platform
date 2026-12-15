# ADR 0027: GeoLocation flag resolution — one chain for every level, raster candidates and a vectorizer sidecar

## Status
Accepted for implementation (2026-12-15; decisions of André recorded below; code on a branch, not merged or deployed; amends ADR-0014 for the flag step of the artifacts workflow)

## Context
`GeoLocationFlagService` resolves the flag of a GeoLocation through a chain of providers (FlagCDN → Wikimedia/Wikidata → Gemini → local geometric SVG, see ADR-0014).
Reading the code on 2026-12-14 showed:
- **FlagCDN supports only COUNTRY.** The Wikidata lookup only works from an ISO code (`isoStatementFor`: P298/P297 for countries, P300 for provinces); for CITY and DISTRICT it returns `null`.
  So a city only gets a flag from a Wikipedia thumbnail whose file name contains "flag" (rare), then from Gemini (bulkhead of 2 concurrent calls, fails fast), then from a generic gradient.
- The last two are **not flags**: Gemini draws an invented one ("não oficial") and the fallback is a gradient with the code. The stored asset does not say which one it is, so nobody can measure how many flags are real.
- Only SVG is accepted; a PNG/JPG flag that exists on the web is thrown away.

## Decision (André, 2026-12-15)
1. **One chain for every GeoLocation type/level.** `supports()` is true for every type; level-specific shortcuts (FlagCDN for countries, static tables, ISO lookups) stay as *fast paths* at the head of the chain, not as the only path.
   For types without an ISO code the Wikidata item is found by **name + context** (parents up to the country) and accepted only if P17/P131 match the context.
2. **Stage A — official SVG, best quality first**: Wikidata P41 → static Commons tables → Commons file search (`Flag of <name>` plus context, SVG only) → Wikipedia (pt/en/de/local language) thumbnails with a flag-like file name.
   Among several SVGs prefer: no embedded raster (`<image href="data:…">`), a 3:2–2:1 `viewBox`, a rank given by Wikidata (preferred rank), smaller file when equal.
3. **Stage B — raster candidates (1 to 5)**, only when stage A found nothing: Wikidata P41 (non-SVG) → Commons search (non-SVG) → Wikipedia thumbnails → **open web image search** with the maximum context (name, type, parents, country, terms in the local language such as `bandeira|flag|Flagge|drapeau|bandera|Wappen`).
   Candidates are ranked **without downloading** when the source gives metadata (Commons `imageinfo`: width, height, size, mime, license), else after a HEAD/partial GET: resolution, flag-like aspect ratio, flag-like title, license known. The **coat of arms (P94)** is accepted as a candidate only when no flag candidate exists, and is tagged `COAT_OF_ARMS`.
4. **Stage C — vectorize each candidate (always try, first experiment)** in a **sidecar** of the BookAnything backend pod. The sidecar traces the image (VTracer), renders the SVG back (resvg) at the report size and scores it against the source (structural similarity). The backend keeps the candidate with the best score above a threshold.
   If André's experiment shows traced SVGs look bad, the fallback decision is: trace only low-colour images and embed the raster (`<image>` inside an SVG) for the rest. That is a configuration change (`vectorize-mode`), not a redesign.
5. **Stage D — Gemini** (as today, tagged `AI`), then **Stage E — local geometric fallback** (tagged `FALLBACK`).
6. **Provenance is stored** in the asset `json_metadata`: `flagOrigin` (`OFFICIAL_SVG`, `TRACED`, `RASTER_EMBEDDED`, `COAT_OF_ARMS`, `AI`, `FALLBACK`), `sourceUrl`, `license` when known, `vectorizerScore`, `candidatesTried`.

### Vectorizer sidecar
- Container `bookanything-flag-vectorizer` in the same Pod as `bookanything-monolith-backend-01`, listening on `127.0.0.1:8090` only (no Service, no new NetworkPolicy rule). Python 3.12, VTracer, `resvg-py`, Pillow, NumPy; non-root `USER 10001`, read-only root filesystem, no egress needed, resource requests/limits set (CPU-bound work must not starve the JVM).
- API: `POST /v1/vectorize?width=900&height=600` (raw image body, `Content-Type` of the image) → `{svg, score, colors, inputBytes, svgBytes}`; `GET /healthz`. Limits: input 10 MB, 25 Mpx, per-request timeout; SVG output is sanitised again by the backend before it is stored (same rules as the Gemini SVG: no `<script>`, `<foreignObject>`, `on*=`, `javascript:`).
- **Fail-open**: if the sidecar is down or times out, stage C is skipped and the chain continues to Gemini; the activity does not fail.
- Build/deploy: a second image needs its own Tekton pipeline and the sidecar container in `bookanything-platform-chart` (`templates/monolith.yaml`). That is **not** applied by this ADR: it needs André's go-ahead (cluster change).

### Open web image search
The search is behind a port (`FlagImageSearchPort`) with these adapters: Commons, Wikipedia and a *web* adapter. The web adapter is **off until an engine is chosen**: a commercial API needs an account and a key (Brave, Google PSE, Bing), a self-hosted **SearXNG** in the cluster needs none but queries public engines from the lab IP. Decision pending with André.
Images from the open web may be copyrighted: only the *derived* vector/raster used inside the tenant's PDF report is kept, `sourceUrl` and (when known) the license are stored, and Commons/Wikidata results always rank first.

### Implementation notes (2026-12-15, branch `feat/geolocation-flag-chain-vectorizer` of `bookanything-platform`)
- Name + context lookup: Wikidata `wbsearchentities` (up to 10 hits) and a batch `wbgetentities`; a hit is accepted only when its P17 country has the ISO3 (P298) of the GeoLocation's country. GADM names come concatenated ("NeustadtanderWaldnaab"): the name is also tried split at capitals and with the alternative names kept in the details (`varname`, `nlName`). **Not yet measured on a real import**: the base was emptied by the Cleanup test.
- Commons *text search* (CirrusSearch) answered `cirrussearch-too-busy-error` during the tests, so it is **not** used: candidates come from Wikidata P41/P94 (+ the Commons `imageinfo` API for size and license), Wikipedia article images, and the optional web search.
- Real case checked: Traunstein (a city) has a GIF flag (P41, 360x216, public domain) and an SVG coat of arms (P94); traced by the sidecar it scores 0.988 and keeps the flag's 5:3 proportions (viewBox 900x540, no padding).
- The sidecar is gated in the chart (`flagVectorizer.enabled: false`); the readiness probe is an `exec` because the kubelet probes the Pod IP and the sidecar listens on loopback only.

### Update 2026-12-15 (after the first real import of Germany)
- **Raster stage on by default** (`FLAGS_RASTER_ENABLED=true`, André's go-ahead): an SVG coat of arms (e.g. Bautzen) and any SVG candidate need no sidecar; raster candidates are skipped while the sidecar is down (circuit breaker, 60 s), so a Pod without the sidecar only pays the first failed call. The chart still sets the variable explicitly when `flagVectorizer.enabled`.
- **429 handling.** The 420 lookups of Germany ran into the Wikimedia rate limit and a transient failure was stored as a permanent `FALLBACK`. Now: (1) the HTTP client slows a host down adaptively (a 429/503 doubles its pacing up to 8 s, successes decay it), honours `Retry-After` up to 30 s, backs off exponentially with jitter without it, up to 5 retries; (2) it tells "does not exist" (404, final, cached) from "could not ask" (429/5xx/timeout); (3) the flag service does not settle for the AI picture or the gradient while a free source could not be asked: the activity throws and Temporal retries (6 attempts, 10 s initial backoff); only the **last** attempt goes on to AI and the fallback. Gemini quota is not spent on a rate-limit accident.
- **Hierarchy as search context.** Wikidata name hits are scored by every ancestor name and by the English label of the province and country (resolved by ISO code, cached): GADM says "Bayern", the description of the right item says "Bavaria". Wikipedia titles try "Name (province)"; SearXNG queries and the Gemini prompt carry the whole path.

## Consequences
- Cities and districts get a real flag whenever one exists on Wikidata/Commons; the generated flag becomes the rare case and is measurable through `flagOrigin`.
- A traced SVG is an approximation of the flag, not the official vector; the metadata says so.
- More HTTP calls per GeoLocation (Wikidata search, Commons, optional web). Wikimedia asks for a descriptive `User-Agent`; calls stay behind `ResilientHttpFetcher` (timeouts, `Retry-After`) and results of the name+context lookup are cached like the ISO lookup is.
- One more container in the backend Pod (~150–250 Mi, to be measured) and one more image to build.
- Rolls back by `application.domain-settings.geolocation.flags.raster.enabled=false` (the default until the sidecar is deployed): the chain is then the one from before this ADR, plus the name+context Wikidata lookup and the provenance metadata.
