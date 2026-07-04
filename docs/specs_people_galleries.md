# Feature: People Galleries (Dedicated Person Pages)

## Problem Statement

GenGallery's face pipeline ([specs_faces.md](specs_faces.md)) detects people, propagates named identities, and writes `person:{slug}` auto-tags into image sidecar YAML. Today the only public surfacing is:

- Person pills on gallery and image pages (linking to hashed **tag listing** pages)
- Standard tag listing pages grouped by gallery (same template as `#sunset` tags)

That does not give visitors a **person-centric** view: one page per identity with a photo grid, cover avatar, bio, and stats. Operators also need **admin control** over whether person galleries exist at all, which identities are published, and optional password protection for the people directory.

The operator (single user, self-hosted) needs a **build-time site generation extension** that:

1. Generates dedicated **person gallery pages** for selected named identities.
2. Generates a hashed **people index** page linked from main nav.
3. Respects **whitelist/blacklist** filters and a global **enabled** flag.
4. Includes **public (non-encrypted) gallery images only**.
5. Reuses existing **`person:{slug}` tag hashes** as person page URLs for smooth migration.
6. Keeps face embeddings and detection metadata **local** (unchanged from face spec).

## Context & Constraints

| Constraint | Decision |
|---|---|
| Audience | Single operator; no multi-user auth or labeling UI |
| Depends on | Face pipeline (`faces` stage) and `galleries/identities.yaml` |
| Deploy | `gengallery push ssh` syncs `public_html` only; `_metadata` crops source stays local until copied as avatars |
| Encrypted galleries | **Excluded** from person page content; detection on source plaintext unchanged |
| v1 media | **Images only** (no video face detection; no video items on person pages) |
| URL scheme | Hashed pages via existing `generate_tag_hash()` (12-char SHA-256 prefix) |
| Pipeline | Extension of **Site generation** stage (after Gallery Index); no new pipeline stage count |
| Feature default | **Disabled** (`people_galleries.enabled: false`) — opt-in |

## Goals

- Generate a dedicated person gallery page per **published** named identity.
- Generate a hashed **people index** at `generate_tag_hash("people:index")` with nav link injected at build time.
- Let the operator enable/disable the feature globally without breaking CLI labeling or face propagation.
- Let the operator **whitelist** and **blacklist** identity slugs (**blacklist wins** over whitelist).
- Auto-select cover avatar from **first positive exemplar face crop**.
- Show display name, optional bio, stats, and photos **grouped by source gallery** (with gallery link + date/title).
- When enabled, **replace** `person:{slug}` tag listing pages with person gallery pages at the **same hashed URL**.
- When enabled, person pills on public gallery/image pages link to person pages; **hide pills** for filtered identities.
- Optional **shared password** protecting the people **index only** (individual person pages reachable via direct hash or gallery pills).

## Non-Goals (v1)

- Video items on person pages.
- Photos from encrypted or password-protected galleries on person pages.
- Per-identity passwords.
- Password protection of individual person pages (index gate only).
- Person gallery pages for anonymous `id_unnamed_*` identities.
- Face bounding-box overlays on public pages.
- Web UI for labeling, curation, or publish toggles (CLI + config only).
- Manual cover photo selection (auto exemplar crop only).
- Deploying raw face crops directory (`galleries/_metadata/crops/`) — only exported avatar copies go to `public_html`.
- Fine-grained per-gallery publish rules for a single identity.

## Requirements

### Functional Requirements

#### Publish eligibility

An identity slug is **published** to the site when **all** of the following hold:

1. `people_galleries.enabled` is `true`.
2. Slug is a **named identity** (does not start with `id_unnamed_`).
3. Slug is **not** on `blacklist` (**blacklist wins** over whitelist).
4. Slug is on `whitelist` **or** `whitelist` is empty (empty whitelist = all named identities eligible).
5. Identity has **≥ 1 public image** after filtering (see Photo collection).

Identities with zero qualifying public photos are **omitted**: no person page, no index card.

#### Photo collection

For each published identity, collect images where:

- Image belongs to a gallery with `encrypted: false`.
- Image has the identity assigned on at least one face with provenance `positive` or `propagated`, **or** has a `person:{slug}` auto-tag in aggregated metadata (tags are authoritative fallback when faces[] export is present).
- Image is listed in `export/metadata/galleries.json` aggregated `images[]` for that gallery.

**Exclude:**

- All images from encrypted galleries (even if labeled in source).
- All images from galleries with `unlisted: true` **unless** the gallery would already appear in public listings (follow same rules as tag listing pages: unlisted galleries are skipped in tag aggregation today — person pages follow the same gallery visibility rules as `generate_gallery_listing_pages` for non-encrypted galleries).

Within each gallery section, sort images by **EXIF `DateTimeOriginal`** descending (newest first), falling back to image `id` / filename — reuse `_gallery_media_sort_key` from `generator.py`.

Gallery sections on the person page are ordered by gallery id descending (consistent with site gallery ordering) unless gallery metadata provides a sortable date (use gallery `date` or `id` YYYYMMDD prefix when present).

#### Person gallery page content

Each published identity renders at:

```
{output_path}/public_html/{generate_tag_hash(person:{slug})}.html
```

Example: slug `alice` → tag `person:alice` → hash `generate_tag_hash("person:alice")`.

Page sections:

| Section | Source |
|---|---|
| Display name | `identities.yaml` → `display_name` (fallback: title-case slug) |
| Bio | `identities.yaml` → `bio` (optional; plain text; markdown filter optional — match site conventions) |
| Cover avatar | First positive exemplar face crop (see Cover avatar export) |
| Stats | Photo count, gallery count, date range (earliest/latest EXIF among collected photos) |
| Gallery groups | One section per source gallery: header with **link to gallery page** + gallery title/date; thumbnail grid linking to image detail pages |

Image thumbnails use existing public thumbnail URLs under `galleries/{gallery_id}/thumbnail/{image_id}.jpg`.

Image detail links use existing paths: `galleries/{gallery_id}/{image_id}.html`.

#### People index page

When `people_galleries.enabled` is `true` and at least one identity is published:

- Generate index at `{output_path}/public_html/{generate_tag_hash("people:index")}.html`.
- Index hash input constant: `PEOPLE_INDEX_HASH_TAG = "people:index"` (not a real auto-tag; index-only namespace).
- Layout: responsive grid of published identities sorted **alphabetically by display name**.
- Each card: cover avatar, display name, stats (photo count, gallery count, date range).
- Each card links to the identity's person page (same hash as `person:{slug}`).
- Inject **nav link** labeled `People` (configurable via `people_galleries.nav_label`, default `"People"`) into site header templates pointing to the build-time index hash URL.

When zero identities are published, do **not** generate the index page and do **not** render the nav link.

#### Cover avatar export

For each published identity:

1. Resolve **first positive exemplar** from `identities.yaml` → `positives[0]` (gallery, image, optional face index).
2. Read source crop from `galleries/_metadata/crops/{gallery_id}/{image_stem}_{face_index}.jpg` (written by face pipeline / `faces show`).
3. If crop missing (stale detection, deleted image): fall back to next positive exemplar; if none available, omit cover (placeholder silhouette in template).
4. Copy (do not symlink) crop to `{output_path}/public_html/people/avatars/{slug}.jpg` at build time.
5. Optionally resize to max 256×256 during export (implementation choice; preserve aspect ratio).

Avatar files are **derived public artifacts** — safe to deploy; they are face crops by design (operator accepts this by enabling the feature).

#### Tag listing page replacement

When `people_galleries.enabled` is `true`:

- **Do not generate** standard tag listing pages (`index.html.jinja` template) for tags matching `{auto_tag_prefix}*` (default `person:*`).
- **Do generate** person gallery pages at the **same `{hash}.html` path** those tag pages would have used.
- Non-person tags (`sunset`, `featured`, etc.) unchanged.

When `people_galleries.enabled` is `false`:

- Generate `person:*` tag listing pages as today (gallery-grouped tag index template).
- Do not generate person gallery pages or people index.

**Sidecar auto-tags:** Continue writing `person:{slug}` tags to image sidecar YAML regardless of `people_galleries.enabled` (face pipeline behavior unchanged).

#### Person pill behavior

Template: `person_pills.html.jinja`. Logic via new template helper `person_pill_href(slug)` or equivalent.

| `people_galleries.enabled` | Identity publish status | Pill on public pages |
|---|---|---|
| `false` | any named, labeled | Show; link to `generate_tag_hash(person:{slug})` (tag listing page) |
| `true` | published | Show; link to `generate_tag_hash(person:{slug})` (person gallery page) |
| `true` | filtered (blacklisted / not whitelisted) | **Hidden** |
| `true` | only appears in encrypted galleries | **Hidden** (zero public photos → unpublished) |
| any | encrypted gallery templates | No links (`link_tags=false` — unchanged) |

When feature is enabled, **do not** show pills for filtered identities even if `person:{slug}` tags exist on sidecars.

#### Optional people index password

When `people_galleries.password` is set (non-empty string):

- Generate a **login gate** for the people index page only.
- Reuse the client-side `GalleryLogin` pattern from `site.js` with a fixed synthetic gallery id: `PEOPLE_INDEX_LOGIN_ID = "people:index"` (matches hash namespace).
- At build time, derive `storage_token_hash_hex` from the configured password using the same HKDF/SHA-256 scheme as gallery login (`deriveStorageTokenBytes(password, "people:index")`).
- Index page structure: login form at `./index.html` (or inline gate — match protected gallery layout) redirecting to `./people.html` (the hashed index content page) after successful login.
- **Individual person pages are not gated.** Direct hash URLs and person pills bypass the index password. This is intentional: the password hides the **directory**, not discovery via gallery browsing.

When `people_galleries.password` is null/omitted: index page is publicly accessible at its hashed URL.

#### Configuration (`config.yaml`)

```yaml
people_galleries:
  enabled: false                   # master switch; default off
  password: null                   # optional shared secret for people index only
  whitelist: []                      # empty = all named identities eligible (minus blacklist)
  blacklist: []                      # wins over whitelist
  nav_label: "People"                # main nav link text when index exists
```

All keys have documented defaults if the entire `people_galleries` section is omitted (`enabled: false`).

**Filter worked example:**

```yaml
people_galleries:
  enabled: true
  whitelist: ["alice", "bob"]
  blacklist: ["bob"]
```

Result: only `alice` is eligible (`bob` blacklisted despite whitelist).

```yaml
people_galleries:
  enabled: true
  whitelist: []
  blacklist: ["carol"]
```

Result: all named identities except `carol`.

#### Identity metadata extension (`galleries/identities.yaml`)

Add optional `bio` field per identity. CLI `faces assign` does not require it; operator edits manually or via future CLI.

```yaml
identities:
  alice:
    display_name: Alice
    bio: "Optional plain-text bio shown on person gallery page."
    positives:
      - gallery: "20240715"
        image: portrait.jpg
    negatives: []
```

- `bio`: optional string; max 2000 characters (enforced at site generation with warning truncate or build error — pick **warn + truncate** at implementation).
- Unknown keys preserved on YAML round-trip (face labeling store must not strip `bio`).

Update `IdentityEntry` in `face_labeling.py` to carry optional `bio: str | None`.

#### CLI commands (v1)

All commands accept optional `PROJECT` path (default: cwd).

| Command | Purpose |
|---|---|
| `gengallery people list [--path]` | Print publish eligibility table: slug, display name, public photo count, gallery count, published yes/no, omit reason |
| `gengallery people preview <slug> [--path]` | Detail view for one identity: stats, galleries, exemplar cover source, filter outcome |

No `people publish` command in v1 — publish control is entirely via `config.yaml` whitelist/blacklist/enabled.

### Technical Constraints

#### Integration points

| Module | Change |
|---|---|
| `generator.py` | Add `generate_people_gallery_pages()`, `generate_people_index()`; skip `person:*` in `generate_gallery_listing_pages()` when enabled; wire nav global |
| `template_helpers.py` | Add publish-filter helpers, `person_pill_href()`, `is_identity_published()` |
| `face_labeling.py` | Preserve `bio` in `IdentityEntry` |
| `constants.py` | `PEOPLE_INDEX_HASH_TAG`, `PEOPLE_INDEX_LOGIN_ID`, `PEOPLE_AVATARS_PUBLIC_DIR`, config keys |
| `commands/people.py` | New subcommand tree |
| `cli.py` | Register `people` subcommands |
| Templates | `person.html.jinja`, `people_index.html.jinja`, `people_login.html.jinja`; update header partial for nav link; update `person_pills.html.jinja` |

#### Pipeline order

Unchanged stage count. People gallery generation runs **inside** existing Site generation (`generator.run()`), after `galleries.json` is available:

```
Images → Faces → Videos → Gallery Index → Site (+ People Galleries)
```

People generation reads:

- `export/metadata/galleries.json`
- `galleries/identities.yaml`
- `galleries/_metadata/crops/` (for avatar export)
- `config.yaml` → `people_galleries`

#### Security & privacy

| Data | Location | Deployed? |
|---|---|---|
| Face embeddings | `galleries/_metadata/embeddings/` | No |
| Detection JSON | `galleries/_metadata/detections/` | No |
| Source face crops | `galleries/_metadata/crops/` | No |
| Exported avatars | `public_html/people/avatars/{slug}.jpg` | Yes (when feature enabled) |
| Person page HTML | `public_html/{hash}.html` | Yes |
| People index HTML | `public_html/{hash}.html` | Yes (password gate optional) |

Operator enabling `people_galleries` explicitly opts into publishing face-crop avatars and cross-gallery photo collections for whitelisted identities.

Encrypted gallery photos never appear on person pages even though face detection runs on source plaintext locally.

### Edge Cases & Error Handling

| Scenario | Behavior |
|---|---|
| `enabled: false` | No person pages, index, or avatars; tag pages and current pill behavior unchanged |
| Identity blacklisted but has positives | CLI labeling works; pill hidden; no person page |
| All positives in encrypted galleries only | Zero public photos → omitted |
| Exemplar crop file missing | Try next positive; else no cover (placeholder) |
| `identities.yaml` missing | No published identities (face CLI creates on first assign) |
| Slug on blacklist and whitelist | **Blacklist wins** → not published |
| Gallery deleted but detection stale | Gallery processor cleanup removes artifacts; person page reflects on next update |
| `bio` exceeds max length | Truncate with build warning logged |
| Password set but index has zero identities | No index/login pages generated |
| Feature enabled mid-project | Next `update` replaces tag pages at same hashes; bookmarks to old tag URLs continue to work |
| Feature disabled after enabled | Regenerate standard `person:*` tag listing pages; remove `public_html/people/avatars/` |
| Image in public gallery but `unlisted: true` on gallery | Follow tag listing visibility: unlisted galleries excluded from person page collection (consistent with tag pages) |
| Manual `person:slug` tag without face assignment | Include image if tag present in aggregated metadata and gallery is public |

## Data Layout

```
.
├── config.yaml                              # people_galleries section
├── galleries/
│   ├── identities.yaml                      # display_name, bio, positives, negatives
│   └── _metadata/
│       └── crops/{gallery_id}/              # source exemplar crops (local)
│           └── {stem}_{face_index}.jpg
└── export/
    └── public_html/
        ├── {hash}.html                      # person pages + people index (hashed names)
        └── people/
            └── avatars/
                └── {slug}.jpg               # exported cover avatars (when enabled)
```

No new files under `export/metadata/` in v1. Person publish state is derived at build time from config + galleries.json + identities.yaml.

### Derived publish manifest (optional debug output)

Implementation may write `export/metadata/people_galleries.json` for operator inspection (not required for site runtime):

```json
{
  "enabled": true,
  "index_hash": "abc123def456",
  "published": [
    {
      "slug": "alice",
      "display_name": "Alice",
      "page_hash": "fed654cba321",
      "photo_count": 142,
      "gallery_count": 8,
      "date_range": {"earliest": "2019-06-01", "latest": "2024-07-15"},
      "avatar_path": "people/avatars/alice.jpg"
    }
  ],
  "omitted": [
    {"slug": "bob", "reason": "blacklisted"},
    {"slug": "carol", "reason": "no_public_photos"}
  ]
}
```

## Templates

### New templates

| Template | Purpose |
|---|---|
| `person.html.jinja` | Single identity person gallery page |
| `people_index.html.jinja` | Grid index of published identities |
| `people_login.html.jinja` | Password gate for index (when password set) |

Follow existing Tailwind / site.css conventions. Reuse thumbnail grid patterns from `gallery.html.jinja`.

### Template globals (additions)

| Global | Purpose |
|---|---|
| `people_galleries_enabled()` | bool from config |
| `identity_published(slug)` | bool after filter + public photo check |
| `person_page_href(slug)` | hashed URL for person page |
| `people_index_href()` | hashed URL for index |
| `people_nav_label()` | nav label string |

Update `person_pills.html.jinja` to use `person_page_href` when published, suppress pill when filtered + enabled.

### Header nav

When index exists, add nav item to shared header partial used by `index.html.jinja`, `gallery.html.jinja`, `image.html.jinja`, and person templates:

```html
<a href="{{ base_path }}/{{ people_index_href() }}.html">{{ people_nav_label() }}</a>
```

## Technical Approach

### Implementation strategy

1. Add `src/gengallery/services/people_galleries.py`:
   - `resolve_published_identities(config, galleries_data, identities_store) -> PublishedIdentity[]`
   - `collect_identity_photos(identity, galleries_data) -> list[GalleryPhotoGroup]`
   - `compute_identity_stats(photos) -> IdentityStats`
   - `resolve_cover_crop_path(identity, project_root) -> Path | None`
   - `export_avatar(slug, crop_path, output_path) -> str | None`
2. Add generation functions to `generator.py` (or delegate to `people_galleries.py`).
3. Modify `generate_gallery_listing_pages()` to skip tags where `is_person_auto_tag(tag)` and `people_galleries.enabled`.
4. Extend `IdentityEntry` + YAML I/O for optional `bio`.
5. Add `commands/people.py` + CLI registration.
6. Add templates + CSS for person pills (existing), person page grid, index cards.
7. Implement people index login using `GalleryLogin` with synthetic id `people:index`.
8. Update `docs/README.md` with operator-facing section (implementation task).

### Photo inclusion algorithm (pseudocode)

```
for each gallery in galleries.json.galleries:
  if gallery.encrypted: continue
  if gallery.unlisted: continue
  for each image in gallery.images:
    slugs = named slugs from image.faces[].identity_id (positive|propagated)
          ∪ person_slugs_from_tags(image.tags)
    for slug in slugs:
      if slug is published(slug):
        append image to identity_photos[slug][gallery.id]
```

### Testing strategy

| Area | Approach |
|---|---|
| Publish filter | Unit tests: enabled/disabled, whitelist, blacklist, precedence |
| Photo collection | Unit tests with synthetic galleries.json fixtures (encrypted excluded, unlisted excluded) |
| Tag page skip | Assert `person:alice` not in tag page output when enabled; person page exists at same hash |
| Pill helper | Template helper tests for published vs filtered vs disabled |
| Avatar export | Temp dir test: crop copied to public path |
| Stats / sort | EXIF ordering within gallery section |
| CLI list/preview | Tmp project with config + identities |
| Password gate | Build output contains login page; hash derivation unit test |

Use `pytest` / `ruff` per project norms.

## Acceptance Criteria

- [ ] `people_galleries.enabled: false` (default) produces no person pages, no people index, no nav link; existing tag pages and pills unchanged.
- [ ] `people_galleries.enabled: true` with eligible identity generates person page at `generate_tag_hash("person:{slug}")`.html`.
- [ ] Same hash URL serves person gallery content instead of tag listing template for `person:*` tags.
- [ ] People index generated at `generate_tag_hash("people:index")`.html` when ≥ 1 identity published.
- [ ] Nav shows `People` link to index hash when index exists.
- [ ] Blacklist wins over whitelist.
- [ ] Empty whitelist publishes all named identities minus blacklist.
- [ ] Encrypted gallery images never appear on person pages.
- [ ] Identity with zero public photos omitted from index and page generation.
- [ ] Cover avatar exported from first positive exemplar crop to `public_html/people/avatars/{slug}.jpg`.
- [ ] Person page shows display name, bio, stats, gallery-grouped photo grid with gallery header links.
- [ ] Photos within gallery section sorted by EXIF date descending.
- [ ] Person pills link to person pages when enabled + published; hidden when enabled + filtered.
- [ ] `people_galleries.password` set generates index login gate; individual person pages accessible without password.
- [ ] `gengallery people list` and `gengallery people preview` report eligibility and omit reasons.
- [ ] `bio` field in `identities.yaml` preserved by face labeling YAML I/O and rendered on person page.
- [ ] Face pipeline auto-tag behavior unchanged regardless of `people_galleries.enabled`.
- [ ] `tests/python` passes; `ruff` clean on new modules.

## Implementation Tasks

- [ ] Add `docs/specs_people_galleries.md` (this document) and link from `docs/README.md`
- [ ] Add constants and config parsing for `people_galleries` section
- [ ] Extend `IdentityEntry` with optional `bio`
- [ ] Implement `people_galleries.py` (filter, collect, stats, avatar export)
- [ ] Implement `generate_people_gallery_pages()` and `generate_people_index()` in generator
- [ ] Skip `person:*` tag pages when feature enabled
- [ ] Add templates: `person.html.jinja`, `people_index.html.jinja`, `people_login.html.jinja`
- [ ] Update header nav and `person_pills.html.jinja`
- [ ] Implement `commands/people.py` + CLI registration
- [ ] Unit tests + generator integration tests
- [ ] Update `docs/README.md` operator section

## Relationship to Face Spec

| Face spec (existing) | People galleries (this spec) |
|---|---|
| Detect, embed, propagate, cluster | Consumes propagation results |
| Write `person:*` sidecar tags | Reads tags + faces[] for photo collection |
| CLI `faces *` commands | CLI `people list/preview` (read-only publish inspection) |
| Crops in `_metadata/crops/` | Exports subset as public avatars |
| No public person pages (v1 face spec) | **This spec adds** optional public person pages |
| Tag listing pages for `person:*` | **Replaced** when `people_galleries.enabled` |

When both features are active, the operator workflow is:

1. `gengallery faces assign …` / `update` (face spec)
2. Configure `people_galleries` in `config.yaml`
3. `gengallery update` → person pages generated
4. `gengallery people list` → verify publish set before deploy

## Risk Assessment

| Risk | Impact | Mitigation |
|---|---|---|
| Face crops on public site | Biometric-adjacent imagery deployed | Opt-in feature; document in README; avatars only for published identities |
| Index password bypass via pills | Directory hidden but person pages discoverable | Documented intentional behavior |
| Tag page URL migration | Bookmarks to person: tag pages | Same hash — content upgrades in place |
| Whitelist empty confusion | Operator expects explicit publish | Document filter rules; `people list` command |
| Stale crops for avatar | Broken cover image | Fallback chain; rebuild crops via `update` |
| Git noise from avatars in public_html | Regenerated each build | Avatars under `public_html/people/` — deploy artifact, not source |

## Open Items (deferred)

- Manual cover override field in `identities.yaml`
- Per-identity publish boolean in identities.yaml (vs config lists only)
- Markdown bios with sanitization policy
- `people_galleries.enabled: true` default flip after stabilization
- Video inclusion when video face detection exists
- RSS/JSON feed of published people index
