# TFT Set 19 (Patch 19.1c) Source Audit

Audit date: 2026-12-15  
Target set / patch: **Set 19 (Prismatic Tour) — Patch 19.1c**

## 1. Crawl & Compliance Policy Summary

All data fetching is executed via `PoliteHttpClient` (`app/http_client.py`) with strict politeness controls:
- **User-Agent**: `TFT-Live-Guide/2.0 (+local-analytics)` (configurable via `USER_AGENT` env var).
- **Per-host rate limiting**: Minimum `1.0s` delay between sequential requests to the same hostname (configurable via `RATE_LIMIT_SECONDS`).
- **Timeout**: `15.0s` per request (configurable via `SOURCE_TIMEOUT_SECONDS`).
- **Retries & Backoff**: Maximum `3` retries on transient network errors, timeouts, `HTTP 429`, and `HTTP 5xx`, using exponential backoff (`base * 2^attempt`) plus uniform jitter, and honoring `Retry-After` headers when returned.
- **Anti-bot / CAPTCHA policy**: No CAPTCHA, Turnstile, or challenge bypass is ever attempted. If a response contains a Cloudflare/Turnstile/CAPTCHA challenge or HTTP 403/503 challenge gate, `PoliteHttpClient` immediately raises `CaptchaBlockedError` without retrying so the source pipeline degrades gracefully.

---

## 2. Source-by-Source Audit

### 2.1 MetaTFT (`https://www.metatft.com/comps`)
- **`robots.txt`**: Checked `https://www.metatft.com/robots.txt` (`HTTP 200`, `User-agent: *`, `Disallow:` — crawling `/` is permitted). `https://api-hc.metatft.com/robots.txt` returns `404` (no restrictions).
- **Preferred Endpoints (JSON API over HTML)**:
  1. `https://api-hc.metatft.com/tft-comps-api/comps_data` (`HTTP 200`, `application/json`, ~287 KB)
     - Top-level `tft_set`: `"TFTSet19"`, `results.data.cluster_details` contains 63 active clusters (`cluster_id: 430`).
     - Fields used: `units_string` (`DA_*19` unit IDs), `name` / `name_string`, `builds` (`unit`, `buildName` item IDs), `build_items` / `top_itemNames`, `levelling` (`Fast 8`, `Fast 9`, `Standard`, `lvl 5`, `lvl 6`, `lvl 7`), `overall.count`, `overall.avg`.
  2. `https://api-hc.metatft.com/tft-comps-api/comps_stats?queue=1100&patch=current&days=2&rank=CHALLENGER,DIAMOND,GRANDMASTER,MASTER&permit_filter_adjustment=true` (`HTTP 200`, `application/json`, ~5.4 KB)
     - Returns `tft_set: "TFTSet19"`, `resolved_patch: {"patch": "19.1", "b_patch_version": "c"}` -> `"19.1c"`.
     - Row `{"cluster": "", "places": [total_boards]}` provides total clustered sample size (`~316k` player boards in 2-day Diamond+ window).
     - Each cluster row provides exact `places[0..7]` placement histogram and `count`.
- **Exact Telemetry Formulas**:
  - `win_rate = places[0] / count * 100`
  - `top4_rate = sum(places[:4]) / count * 100`
  - `avg_placement = sum((i + 1) * p for i, p in enumerate(places[:8])) / count`
  - `pick_rate = count / total_clustered_boards * 100`
- **Notes**: Two fast JSON calls (`~1.2s` total respecting 1.0s rate limit). Positioning uses role/range-aware 4x7 hex mapping (`0..27`) derived from champion `range` and `core_items` carry/tank priority.

---

### 2.2 TFTAcademy (`https://tftacademy.com/tierlist/comps`)
- **`robots.txt`**: Checked `https://tftacademy.com/robots.txt` (`HTTP 200`, `Allow: /`, disallows only `/dashboard/`, `/_app/`, and `/tools/tierlist_maker/*`).
- **Preferred Endpoint (Public JSON API)**:
  - `https://tftacademy.com/api/tierlist/comps?set=19` (`HTTP 200`, `application/json`, ~191 KB).
  - Contains `guides` array (`54` curated Set 19 guides; filtered to `set == 19` and `isPublic == True`).
- **Payload Fields**:
  - `title`, `tier` (`X` mapped to `S`, plus `A`, `B`, `C`), `style` (`1-Cost Reroll`, `2-Cost Reroll`, `3-Cost Reroll`, `4-Cost Fast 8`, `Fast 9`).
  - `finalComp`: units with `apiName` (`DA_*19`), `boardIndex` (`0..27`), and `items` (`DA_*` item IDs). Non-champion trait props (e.g. `TFT19_Demonvision_InfernalIdol`) are filtered via `catalog.resolve_champion`.
  - `earlyComp`: early-game champion `apiName`s and item holders.
  - `tips`: stage-by-stage advice (`[{"stage": "Stage 2", "tip": ...}, ...]`) used to build `early_game` and `level_up_plan`.
  - `augments` + `overlayAugments`: augment `apiName`s resolved via `catalog.resolve_augment`.
- **Notes**: Curated tier list without numerical win-rate/placement telemetry (`win_rate = None`, `avg_placement = None`, `pick_rate = None`); calibrated in `app/merger.py` when not merged with telemetry sources.

---

### 2.3 OP.GG TFT (`https://op.gg/vi/tft/meta-trends/comps`)
- **`robots.txt`**: Checked `https://op.gg/robots.txt` (`HTTP 200`, `User-Agent: *`, `Allow: /`).
- **Preferred Extraction Method (Next.js RSC Flight JSON over HTML)**:
  - `GET https://op.gg/vi/tft/meta-trends/comps` returns `HTTP 200` (`text/html`) embedding Next.js App Router Flight chunks (`self.__next_f.push([1,"..."])`).
  - Inside the decoded RSC stream, the `TftCompsPayloadClient` component embeds a structured JSON payload:
    - `payload.value.generation`: `{"set": 19, "patch": "19.1c"}`
    - `payload.tables.champions`: champion lookup table indexed by `unit.champion` (`DA_*19`)
    - `payload.tables.items`: item lookup table indexed by `unit.items[]` (`DA_*`)
    - `payload.value.comps`: 48 Set 19 Patch `19.1c` compositions with localized Vietnamese `name`, `stats` (`tier`, `winRate`, `top4Rate`, `avgPlacement`, `pickRate`, `count`), `level`, `strategyLevel`, `isReroll`, `units` (`champion`, `items`, `isCore`, `role`, `cell`), and `flexUnits`.
  - Standard-library `html.parser` metadata fallback is retained in case an RSC stream is condensed, while never using external HTML parsers (`bs4`/`lxml`).
- **Units & Scale**:
  - `winRate`, `top4Rate`, and `pickRate` are decimals (`0..1`) in OP.GG's payload and are converted to percentages (`* 100.0`) to align with MetaTFT (`0..100`).

---

### 2.4 TFTactics (`https://tftactics.gg/tierlist/team-comps/`)
- **`robots.txt`**: Checked `https://tftactics.gg/robots.txt` (`HTTP 200`, `User-agent: *`, `Disallow:` — crawling `/` is permitted).
- **Preferred Extraction Method (Webpack Bundle Data Module)**:
  - `GET https://tftactics.gg/tierlist/team-comps/` returns a static React SPA (`HTTP 200`) referencing `/static/js/main.<hash>.chunk.js`.
  - No standalone JSON API is exposed; the React bundle embeds two relevant Contentful-synced JSON modules via `JSON.parse('...')`:
    - Metadata module with `{"Set":"19","Ver":"19.1c",...}` confirming Set 19 Patch `19.1c`.
    - Team comps module containing `232` comps across sets, `40` of which have `"set": [19]`.
  - `tftactics.py` dynamically discovers the `main.*.chunk.js` script URL from the tierlist HTML, locates the webpack JSON module containing `"set":[19]` and `"characters"`, and parses the escaped JS string literal cleanly using stdlib.
- **Payload Fields**:
  - `name`, `tier` (integer `1` -> `S`, `2` -> `A`, `3` -> `B`, `4` -> `C`), `playstyle`, `description`.
  - `characters`: `name`, `position` (`"p1"`..`"p28"`, mapped to `0..27` hex index via `int(pos[1:]) - 1`), and `items` (display names resolved via `catalog.resolve_item`).
  - `mid`: mid/early transition champion names resolved via `catalog.resolve_champion`.
- **Notes**: Curated tier list without numeric win-rate/placement telemetry (`win_rate = None`, `avg_placement = None`, `pick_rate = None`).
