# Changelog

All notable changes to Shelter Finder are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.8.0] — 2026-12-23

The followed people can be changed after the first setup.

### Added
- "People to protect" in the options, first page of the menu. At least one person
  is needed.
- The shelters around an added person are searched right away, or as soon as
  their position is known. It can take a few minutes; the previous list stays in
  use meanwhile, and after a failure.

### Changed
- The three sensors of a person who is no longer followed are deleted. Those of
  the others keep their names and settings.
- The `shelter_list` attribute of `binary_sensor.alert` is `outdated` during any
  replacement of the list, no longer only when the list is too old.

### Upgrading
- The shelter list is downloaded once more, in the background: the saved one does
  not tell around whom it was downloaded.

## [0.7.0] — 2026-12-22

Places suited to the danger: without an alert, the map shows the
most versatile ones; during an alert, those suited to that threat.

### Added
- Underground car parks, a new type of place (`underground_parking`), also for
  custom places.
- Parks and sports pitches are searched, as open spaces (at least 50 m wide, the
  20 nearest per person).
- Town halls and hospitals mapped as `amenity` are searched, and
  `military=bunker` elements, kept only if marked as a shelter for people.
  Large parks and hospitals mapped as relations are read.
- "Dangers to consider" in the options, page "Shelter search".
- Card: one pictogram per type, a line that says what the places are chosen for,
  French type names and suited threats when a place is tapped.
- `rated_for` attribute of `binary_sensor.alert`, and `rating` and `good_for`
  for each of its places.
- `&` joins two conditions in one custom OpenStreetMap tag.

### Changed
- `sensor.*_shelter_nearest`, and the distance and ETA sensors, now describe the
  recommended place, not always the nearest one. The names of the entities do
  not change.
- Recommendation: rating of the type, minus one point per 5 minutes of travel.
  Without an alert, the rating is the mean over the enabled threats.
- The option of enabled threats now has an effect.
- During an alert, a place rated under 3 for the threat is never recommended.
  No place at all may be proposed: the notification then says so.
- During an alert, the map and the sensors show the place sent to the phones.
  After the last reminder, or once safe, they follow the person.
- The `score` attribute of the nearest sensor has a new scale: about 10 or less,
  may be negative.
- The `shelters` attribute of `binary_sensor.alert` is no longer kept in the
  history.
- Without an alert, someone far from every known place is shown the best one
  within 15 km in a straight line. Beyond, no place is proposed.
- Travel times without a real route use the option "I go to the shelter", once
  saved, instead of the choice made at the first setup.
- Open spaces are rated 1 instead of 3 for a flood: parks are often in flood
  plains. They are never recommended during one.
- Notifications give the type of the place in French.
- Card: smaller markers for average places, unsuited places hidden during an
  alert, walking times only up to 10 km. The star is always on top. Where places
  are close together, only the best rated are drawn: the others appear when
  zooming in, and the line above the map says so. Places added by hand are always
  drawn.
- Only nearby places of the same type, less than 50 m apart, are merged.
- Parks and pitches do not count to widen the search.

### Fixed
- Ordinary railway stations are no longer taken for metro stations. A metro
  station is presumed underground unless OpenStreetMap says otherwise, so a few
  elevated ones may remain.
- Places that are closed, under construction or only planned are left out, metro
  stations among them.
- Bus shelters, picnic shelters and other open ones are gone: only closed huts
  (`basic_hut`, `weather_shelter`) are kept.
- Ruins, abandoned and historic works are no longer proposed. Of the bunkers,
  only a `building=bunker` without a type, or one marked as a shelter for people
  (`bunker_type`), is kept. `military=bunker` alone is refused.
- Private places and places without access are left out.
- A failure of the route server no longer leaves a person without a place:
  straight-line distances are used.
- The map shows the new place even when the person has not moved.
- The places leave the map while the integration is reloaded or once removed.

### Upgrading
- The saved shelter list is downloaded again at once. Until it succeeds, the
  stations, shelters and bunkers of the old list are not used.
- With your own OpenStreetMap tags, nothing is left out: a place that would be
  refused is listed as a plain shelter.

## [0.6.9] — 2026-12-22

The map background works again: CARTO now asks for a key.

### Added
- Card options `tile_url` and `tile_attribution`, to choose the map provider.
- One button per person, and one for everybody, above the map.
- A message when the map background is not available, for example outside of
  France with Plan IGN.

### Changed
- The background comes from Home Assistant (2026.10 or later), else from Plan IGN
  (France only), instead of CARTO.
- The map opens on the logged-in person, else on the home, with the people within
  10 km. It used to show everybody, on top of each other when far apart.
- The map keeps its position when its page is left and opened again.
- Real routes: one request per person for all the shelters (up to 50), shared by
  the sensors and the alert, instead of up to 30. An own server that does not
  offer the `table` service of OSRM still works, with one request per shelter.
- The public route servers get at most one request per second, alerts first, and
  none for as long as they ask after a "429 Too Many Requests". An alert waits
  2.5 seconds at most, then uses straight-line distances.

### Fixed
- The map card was often missing ("Custom element doesn't exist:
  shelter-map-card"), when it loaded before the frontend of Home Assistant.
- Browsers could keep the card of the previous version after an update.
- The browser console shows the real version of the card.
- Real routes and straight lines were compared with each other when the server
  answered only in part, or beyond the ten nearest shelters: shelters without an
  answer were unduly preferred. Shelters that cannot be reached are left out.

### Security
- Shelter names and types, names of people and sensor states are no longer
  inserted as HTML in the map. Shelter names come from OpenStreetMap, which
  anyone can edit.
- The log no longer holds the position of a person when the route server fails.

## [0.6.8] — 2026-12-22

Simple options. The options are now a menu of four pages in plain
language, and the integration no longer depends on Overpass to start. Nothing has
to be done: the saved settings are kept as they are.

### Added
- The Météo-France key is checked when it is saved. A refused key is reported on
  the field and nothing is saved; if the service does not answer, the key is
  saved with a warning.
- The options menu tells the state of the automatic alerts.
- Speakers and voices (engines and `tts.*_say` services) are chosen from a list.
- Names and help texts, in French and English, for every option and choice of
  the options and of the first setup.
- `shelter_list` attribute on `binary_sensor.alert`: `searching`, `missing`,
  `outdated` or `up_to_date`. The map card tells when there is no recent list.

### Changed
- The integration starts without waiting for Overpass. The saved list is used at
  once, however old, and the new one is downloaded in the background.
- A failed download is tried again after 5, 15, 30 and 60 minutes, then every
  hour, instead of after 24 hours.
- When Home Assistant starts, the shelter search and the Météo-France alerts
  begin once it has started: people and phones are not known before.
- `shelter_count` is empty instead of 0, and the shelter sensors are unavailable,
  while no list could be downloaded.
- The options are four independent pages (automatic alerts, phones and speakers,
  shelter search, advanced settings), each saved on its own, instead of four
  forms in a row.
- Distances are entered in kilometers and the volume in percent. They are still
  stored in meters and from 0 to 1.
- Two alert levels are offered: orange or red, and red only. `minor` and
  `moderate` are kept, and shown, on the installs that use them.
- Météo-France alerts can no longer be turned on without a key.
- The route server shown is the one really used, whatever mode was saved.

### Fixed
- Overpass being down no longer keeps the whole integration, alerts included,
  from starting.
- The shelter sensors are computed again when the list changes, or when someone
  is located for the first time, and the list then covers that person.
- The installation notice no longer says "0 shelters found" before the search is
  over.
- An alert no longer postpones the next download by 24 hours, and
  `refresh_shelters` no longer makes every later update ignore the saved list.
- An unreadable cache file is no longer taken for an empty list.
- Options saved while the integration is starting are applied. They were saved
  but ignored until the next restart.
- Saving the options no longer drops the settings that the forms do not show.
- Changing between walking and driving stores the matching public route server at
  once. A personal server is never replaced by this change.
- An address typed for a personal route server or Overpass is checked.
- A clear message when Shelter Finder is already set up.

## [0.6.7] — 2026-12-22

Alert chain. **Up to version 0.6.6, the alert and drill buttons and the webhook
sent nothing**: no notification and no voice announcement. Only the
`trigger_alert` service and Météo-France alerts did. The "I'm safe" button of
the notifications and the reminder options had no effect either.

**Action recommended:** press a drill button and check that every phone receives
it, then allow critical alerts on each phone (see the README).

### Added
- Reminders to people who have not confirmed they are safe, with their shelter
  recomputed from their current position. The maximum counts the reminders sent
  after the first notification; 0 disables them.
- Real alerts bypass silent mode (iOS critical alert, Android alarm stream), if
  the phone allows it. Drills and end-of-alert notices never do.
- An end-of-alert notification when an alert is cancelled.
- A persistent notification in Home Assistant when a person has no phone.
- `persons_total` attribute on `binary_sensor.alert`.
- `drill` field and the `police` and `open_space` shelter types in the service
  descriptions; labels for the notification options.

### Changed
- The service, buttons, webhook and Météo-France share the same path: entities,
  notifications, voice. None of them waits for the messages to be sent.
- Phones are found through the `mobile_app` trackers linked to the person first
  (all of them are notified), then by name. A partial name must now match whole
  words and a single phone: some installs need to link the phone to the person.
- Each notification replaces the previous one instead of piling up.
- The webhook uses the optional `message` field, which was ignored.
- Météo-France notifications start with the warning itself, for example
  "Vigilance rouge canicule (75)".
- A drill is refused, with an error, while a real alert is active.
- The voice service option also accepts a `tts.xxx` engine.

### Fixed
- The "I'm safe" button works. An old notification cannot confirm a new alert.
- People without a position or a known shelter are alerted too, without a
  navigation link. The voice announcement no longer needs a shelter either.
- Slow or failing routing, or one failing phone, no longer holds up the others.
- A forgotten drill no longer hides a Météo-France alert, which now replaces it.
- Voice announcements work with `tts.speak`, the only action of recent
  installs: it was called without a speech engine, and refused.
- The README gives the real entity ids of the drill buttons.
- Two voice announcements in a row no longer leave the speakers at the alert
  volume.

## [0.6.6] — 2026-12-22

Reliable alerts. **Automatic alerts did not work in versions 0.6.0 to 0.6.5**:
the Météo-France feed they polled does not exist any more (404), Géorisques does
not publish alerts, and a 10 km filter around the department centre excluded
almost every home. None of this was visible.

**Action required:** create a free Météo-France API key and enter it in the
options (see the README). Without it, no automatic alert is received.

### Added
- Options for the Météo-France API key and the department (optional).
- `binary_sensor.alert_source_problem`, with the last success and last error.
- Repair issues: after 3 failures in a row, at once for a missing or refused
  key, and during the 30 days before the key expires.

### Changed
- Météo-France: official `DPVigilance` API. Only warnings in force now trigger,
  never tomorrow's. The map is downloaded at most every 5 minutes.
- Alerts are matched on the department of `zone.home`, found with
  geo.api.gouv.fr (the home position is sent to it) unless the option is set.
- An alert getting worse (orange to red, or a more severe one) is announced
  again. A lesser one of the same threat type is not.
- Changed options apply at once, without a restart.
- Requests to external services carry a generic User-Agent (name and version).

### Fixed
- A failing source is no longer read as "no alert", and no longer cancels an
  active alert.
- `binary_sensor.alert` now turns off when an alert is cancelled automatically.
- A real alert hidden by a drill or a manual alert triggers once that one is
  cancelled, instead of being lost.
- Public walking routes were driving routes: they now use the pedestrian server
  routing.openstreetmap.de. Saved addresses are corrected at load; self-hosted
  servers are left alone.
- Overpass error pages and error remarks are failures: the next server is tried
  and no empty result is cached.
- The first alert poll no longer delays the setup.

### Removed
- Géorisques source: it lists permanent risks, not alerts. A saved option is
  ignored with a warning.
- Alert radius option, no longer used.

## [0.6.5] — 2026-04-14

Cleanup sprint closing the remaining v0.6 enhancement backlog (#16, #17, #19,
#20, #21). Audit-driven follow-up to PR #22 — most items were already resolved
by earlier commits; this release verifies state, lands the one remaining code
change (drill button per threat), and closes the issues.

### Added
- One drill button per entry in `THREAT_TYPES` (storm, earthquake, attack,
  armed_conflict, flood, nuclear_chemical) so users can rehearse every
  response plan, not just storm (#21 N4). The default storm drill button
  keeps its legacy `unique_id` so existing installs are unaffected.

### Internal
- Audited and confirmed the following were already landed by earlier commits:
  per-entry `hass.data[DOMAIN][entry.entry_id]` layout with services that
  iterate over entries instead of reading a shared global (#16); closest-person
  TTS selection via `min(..., key=distance_m)` and non-blocking announce via
  `hass.async_create_task` (#17); `CONF_PROVIDER_ALERT_RADIUS_KM` schema uses
  `vol.Coerce(float)` (#19); `AlertProviderManager.async_stop` logs non-
  CancelledError exceptions at debug level (#20); `routing.py` has no duplicate
  imports (#21 N1); `_haversine_km` lives in `_geo.haversine_km` (#21 N2);
  `_parse_iso8601` lives in `alert_providers.base.parse_iso8601` (#21 N3);
  regression test guards `get_best_shelter` against mutating cached shelter
  dicts (#21 N6); `_FakeCoordinator.trigger` in the provider-manager tests
  accepts `drill=False` (#21 N8).

## [0.6.4] — 2026-04-14

### Added
- New shelter type `police` with OSM tag `amenity=police`. Scored high for `attack` threats (9/10, just below bunker and metro) — police stations offer armed personnel, solid construction, and communications. Moderate score for `armed_conflict` (6/10, they may be targeted themselves) and standard for other threats. Extend or override via `shelter_finder_scores.yaml`.

## [0.6.3] — 2026-04-14

Safety-critical scoring fix exposed by the v0.6.2 per-person refresh.

### Fixed
- **Safety-critical:** the recommended best shelter for a given person could be
  20+ km away even when much closer alternatives existed. After v0.6.2, shelters
  fetched around other configured persons enter the global shelter pool, and a
  high type-score shelter far from person D (e.g. a metro station 22 km away in
  a neighbor's zone, score 90) could outrank a closer, lower-type shelter near
  person D (e.g. a mairie 500 m away, score ~80) because `rank_shelters` weights
  shelter type 10x over distance. Per-person best-shelter selection now applies
  a strict haversine distance cutoff *before* ranking: shelters beyond
  `search_radius × 1.5` are excluded outright. If fewer than 3 candidates remain
  the cutoff is widened once to `search_radius × 3`; only when zero shelters
  remain at 3x does the sensor report no shelter (person genuinely isolated).
  This guarantees that a close-by shelter is always preferred over a distant
  one with a slightly better type-score.

## [0.6.2] — 2026-04-14

Safety fix for households with multiple tracked persons.

### Fixed
- Shelter refresh now queries Overpass around **each configured person's
  current location** instead of only around `zone.home`. Previously, with
  two or more persons configured in different parts of town (e.g. one at
  home, one at work), only the `zone.home` area was covered — the other
  person(s) had no nearby shelters discovered at all, which defeats the
  point of per-person nearest-shelter routing during an alert. Each
  person now gets their own Overpass query with the same adaptive-radius
  widening; results are merged and deduplicated by OSM id (or rounded
  coordinates when the id is missing). `zone.home` is still used as a
  last-resort fallback when no tracked person has a known location.

## [0.6.1] — 2026-04-14

Post-release polish sweep closing the v0.6 code-review findings. No user-facing
config changes; existing installs upgrade in place.

### Changed
- TTS voice announcements now pick the closest person (minimum `distance_m`)
  instead of relying on arbitrary dict-iteration order, matching the spec.
  (#17)
- `_send_alert_notifications` schedules the TTS flow via
  `hass.async_create_task`, so push notifications are no longer serialized
  behind TTS playback + volume restore (which can take 10+ seconds on slow
  speakers). (#17)
- Meteo France provider now maps `neige-verglas` (snow/ice) and `canicule`
  (heatwave) vigilance bulletins to the `storm` threat type, so those
  advisories actually trigger alerts. (#18)
- Options flow now validates `provider_alert_radius_km` as a float
  (`vol.Coerce(float)`), accepting fractional radii instead of int-only. (#19)

### Fixed
- `AlertProviderManager.async_stop` no longer silently swallows
  non-`CancelledError` exceptions during shutdown — they are logged at
  debug level with `exc_info` so real shutdown failures are surfaced. (#20)

### Internal
- `const.py` consolidated: merged the legacy OSRM block with the v0.6 block,
  dropped plan-aligned aliases (`CONF_POLLING_INTERVAL`, `CONF_ALERT_RADIUS`,
  `CONF_AUTO_CANCEL`, `CONF_MIN_SEVERITY` and their `DEFAULT_*`/`MIN_*`/`MAX_*`
  siblings), dropped the `THREAT_TYPE_LABELS_FR` alias, and documented that
  `attack` / `armed_conflict` are deliberately not mapped by any FR-Alert
  provider. Call sites in `__init__.py` and tests use the canonical
  `CONF_PROVIDER_*` / `PROVIDER_POLL_INTERVAL_*` names. (#15)
- Dropped the `hass.data[DOMAIN]["alert_coordinator"]` and
  `["tts_service"]` globals — they would have collided with a second
  config entry. Per-entry storage under `hass.data[DOMAIN][entry.entry_id]`
  is the only location; service handlers and the webhook iterate entries.
  `_send_alert_notifications` takes an explicit `tts_service` kwarg from
  its caller. Single-entry behavior is unchanged. (#16)
- DRY helpers: extracted `haversine_km` to a shared `_geo` module (replaces
  duplicated implementations in `alert_provider_manager` and
  `alert_providers/meteo_france`); moved `parse_iso8601` to
  `alert_providers/base`. Cleaned up duplicate `OrderedDict` / `asyncio`
  / `TRAVEL_SPEEDS` imports inside `routing.py`. Added a TODO on
  `ShelterDrillButton` documenting the `"storm"` hardcode. Test coverage
  expanded: regression test now calls `get_best_shelter` twice to guard
  against repeat-enrichment leaks, and the `_FakeCoordinator.trigger` in
  `test_alert_provider_manager` mirrors the real signature's `drill=False`
  kwarg. (#21)

## [0.6.0] — 2026-04-14

Major feature release: real routing, drill mode, voice announcements, and French government alert integration.

### Added
- **OSRM real walking routing** with automatic haversine fallback on error. In-memory LRU+TTL cache (500 entries, 5 min) and top-N batch prefilter keep per-poll HTTP calls bounded. Configurable via Options → Routage (public server or self-hosted URL, walking/driving). (#9)
- **Drill mode** — `shelter_finder.trigger_alert` accepts a `drill: true` parameter for practice alerts. Yellow "EXERCICE" banner in the Lovelace card, `[EXERCICE]` prefix on push notifications, normal priority, and "Ceci est un exercice." voice prefix. New `button.shelter_drill` entity. (#10)
- **TTS voice announcements** on media players when an alert fires. Auto-detects available TTS service (`google_translate_say` / `cloud_say` / `speak`), saves and restores speaker volume, and speaks the closest shelter in French with distance + ETA. Configurable via Options → Notifications. (#11, #12)
- **FR-Alert providers** — polling integration with two French government alert sources:
  - Georisques (floods, earthquakes, industrial/ICPE risks)
  - Meteo France vigilance (storms, floods)
  Each alert auto-triggers `shelter_finder.trigger_alert` when the threat zone is within the configured radius. Deduplication by `alert_id`, severity gating, and optional auto-cancel on expiry. Configurable via Options → Sources. (#13)
- **Multi-step OptionsFlow** — the options page is now a 4-step wizard (Sources & Rayon, Routage, Notifications, Avancé) to accommodate the new v0.6 config surface. (#8)

### Changed
- `AlertCoordinator.get_best_shelter()` is now async — integrators calling it directly must `await` it. (#9)
- Push notifications and TTS announcements in drill mode use distinct styling so they can't be mistaken for a real alert. (#10)

### Fixed
- Consolidated duplicate `THREAT_LABELS_FR` / `THREAT_TYPE_LABELS_FR` constants, corrected `CONF_TTS_VOLUME` voluptuous validator (float 0.0–1.0), and made `build_shelters_by_person` properly async. (#12)
- `AlertCoordinator.get_best_shelter()` no longer mutates the shared shelter dicts cached in `ShelterUpdateCoordinator.data`; enrichment (`eta_minutes`, `route_source`, `distance_m`) is written to a shallow copy so state from one alert (e.g. a drill) can't leak into the next.
- Georisques FR severity labels (`faible` / `moyen` / `fort` / `tres_fort`, plus numeric `1`–`4`) are now translated to the English keys that `SEVERITY_RANK` / `meets_min_severity` understand. Without this, every Georisques alert was silently filtered out at the default `min_severity="severe"`.
- `CONF_OSRM_MODE` (the `public` vs `self_hosted` selector in Options → Routage) is now read at setup and compared against the configured URL; a `_LOGGER.warning` is emitted when the mode and URL disagree. Does not block startup.

## [0.5.0] — 2026-04-13

See git history.

## [0.4.1] — 2026-04-13

Force HACS cache refresh with corrected entity IDs.

## [0.4.0] — 2026-04-13

Initial HACS-ready release.
