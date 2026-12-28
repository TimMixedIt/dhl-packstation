# Changelog

## 1.0.0

First 1.0 release. Stations, entity IDs, dashboard cards and package alarms carry over from 0.8.0.

- Includes everything from the 0.8.1 betas below: the parcel size check, fresh counts when leaving home, messages with a repeat button for searches without a match, the `dhl_packstation_alarm` event, station selection in the action editor, diagnostics and public holidays.
- DeinFach lockers were checked against DHL's location finder on 2026-12-29: they are still reported as DeinFach with live counts.

**Behavior changes since 0.8.0.** Searches that end without a match now send a message. Searches limited to access hours wait on nationwide public holidays at stations without 24/7 access.

## 0.8.1b2

Beta for testing.

- Add "Will my parcel fit?": enter length, width and height to get the compartment size. It is part of the package alarm and the card's own package input, where the result can be added as a parcel, and an optional section of the single-station card (`show_size_check`) that shows the free compartments. S to L use guide values from third-party measurements, XL DHL's maximum of 75 × 60 × 40 cm.

## 0.8.1b1

Beta for testing.

- A departure alarm now asks DHL for current counts when the person leaves home, and uses the last successful answer if that request fails. A pause requested by DHL still applies.
- A package search that ends without a match now sends a message, including searches with a deadline that were started by automations. Mobile app messages have a button that repeats the search, for the same 1 or 4 hours or otherwise for 1 hour. Stopping a search stays silent.
- Name and describe the departure fields of the `start_alarm` action in German and English.
- Fire a `dhl_packstation_alarm` event when a search matches or ends without a match, for automations.
- Pick stations from a device list in the action editor. DHL identifiers keep working in YAML.
- Show the card picker names and descriptions in German or English.
- Add a diagnostics download without location data, and a repair notice after 24 hours without current counts.
- Treat scheduled access as unknown on nationwide German public holidays unless a station is accessible 24/7. Searches limited to access hours wait until the holiday is over. State holidays are not considered.

## 0.8.0

- Add optional station recommendations, comparisons for a two-stop drop-off, a weekly heatmap, and historical drop-off windows for the full package request.
- Add a compact multi-station card and a single-station drop-off tile.
- Start a package alarm when a tracked person leaves home, with an optional 30-minute follow-up search.
- Add entities for operating status, scheduled access, today's DHL utilization, total compartment capacity, and services. Exclude stations reported out of operation from planning and alarms. Includes [PR #12](https://github.com/TimMixedIt/dhl-packstation/pull/12).
- Calculate historical dashboard views on demand, improve station overview rendering, and keep fresh counts available when notification delivery fails. Prevent duplicate alarm submissions during dashboard refreshes.

**Field-test note.** On HA 2026.10.4 and 2026.11.1, the native Mobile App integration sent a single notification with the expected directions to a local test endpoint. Receipt and opening the route on a physical iPhone are pending. The 48-hour field run continues on the tested beta build.

## 0.8.0b3

- Load historical dashboard calculations on demand and speed up station overview rendering.
- Keep fresh DHL counts available when notification delivery fails, and prevent duplicate alarm submissions during dashboard refreshes.

- Document the path to 1.0, beta checks and the rollback procedure.

**Field-test note.** Automated coverage includes the departure alarm. Delivery of the departure push and its navigation link still need to be verified on a real iPhone.

## 0.8.0b2

- Add operating status, scheduled access, today's DHL utilization, total compartments and services as entities.
- Show operating status and total compartments in the station details.
- Add entity state icons and icons for the package-alarm actions.
- Use DHL's explicit access hours for the access entity and update the utilization entity at midnight in Germany.
- Exclude stations explicitly reported out of operation from active package planning and alarms.
- Add capacity and services as diagnostic entities that users can enable when needed.

## 0.8.0b1

- Add optional station recommendations and a two-station drop-off plan to the overview card.
- Add an optional weekly heatmap and historical drop-off windows for the full package request.
- Add a compact multi-station card and a single-station delivery tile.
- Let individual package alarms check availability when a selected person leaves home, with an optional 30-minute follow-up search.

## 0.7.0

- Promote the tested 0.7.0b3 functionality to stable and preserve the collapsed card state if a dashboard update arrives at the same time.
- Customize station columns and status lines, filter favorites, and keep the overview from jumping on unchanged dashboard updates.
- Choose navigation providers for the cards and package-alarm notifications. Thanks to @Benni1123 for [PR #10](https://github.com/TimMixedIt/dhl-packstation/pull/10).
- Run package searches in parallel with separate recipients and deadlines. Save reusable searches as templates.
- Show typical time windows by weekday and compartment size using locally recorded availability.
- Filter nearby stations by station type and display availability during setup.

## 0.7.0b3

- Customize the overview columns, row details, heading and favorite filter, and keep station details stable on unchanged dashboard updates.
- Choose Apple Maps, Google Maps or OpenStreetMap for card links and individual package alarms. Thanks to @Benni1123 for [PR #10](https://github.com/TimMixedIt/dhl-packstation/pull/10).
- Count all search results even when a favorite filter hides a match, and show scheduled access only once in the station row.
- Includes the typical time windows and parallel package alarms from the local 0.7.0b2 build.

## 0.7.0b2

- Show typical time windows by weekday and compartment size using locally recorded availability.
- Run parallel package searches with independent recipients, station selections and deadlines. Existing alarms and automations continue to use the default search.

## 0.7.0b1

- Add an optional quick status to the overview for scheduled access, the age of DHL data and the next regular mailbox collection.
- Save reusable package-alarm templates per Home Assistant account and set an optional deadline that survives a restart.
- Mark favorites in the card editor and reveal suitable alternatives in the comparison when none of the favorites fits.
- Filter the postal-code search by station type or display availability and show the reported operating mode in the standard setup dialog.

## 0.6.0

- Find Poststations by postal code and hide stations that are already configured.
- Show Poststation display operation and mailbox collection times when DHL provides them. Limit the optional collection request to three seconds.
- Set a name for each station in the overview and toggle the compartment availability notice in both cards.
- Load card modules from revision-specific URLs so browsers pick up updates to the bundled cards.

## 0.5.0

- Show display or app operation and regular station access hours on both cards.
- Rank stations for a package request, optionally allow larger compartments and require scheduled access, and add navigation to alarm notifications.

## 0.4.0

- Support DeinFach lockers listed by DHL, including live compartment counts when DHL provides them.
- Start a persistent one-time package alarm for a mix of exact sizes from the overview card.
- Show total free compartments, Home Assistant long-term statistics, and a measured weekday trend.
- Add postal-code search for nearby lockers and show configured stations on the map.
- Compare station capacity in a compact view and check package fit before starting an alarm.
- Open directions in Apple Maps or Google Maps and clarify where alarm notifications appear.
- Show DHL's weekday utilization when available, with the local weekday trend as a fallback.
- Update the alarm and map panels with a shared toolbar and independent visibility settings.

## 0.3.0

- Set a custom station order in the overview card using the existing `stations` list or the up and down buttons in the visual editor.

## 0.2.0

- First stable release, promoting the tested 0.2.0b2 functionality without runtime changes.
- Regular GitHub release for installation without opting into prereleases.
- Updated version metadata and installation instructions; existing station entries, entity identities and dashboard configurations are retained.

## 0.2.0b2

- Size cards by their own width instead of the browser viewport, fixing stretched compartments and excessive padding in narrow Home Assistant dashboard columns.
- Keep compartment labels inside their yellow shapes with explicit line height, minimum shape height and stable grid rows, including Safari/WebKit.
- Test 280/320/360px cards inside both 400px and 1920px viewports, including label geometry and consistent sizing.
- Run the browser regression suite in both Chromium and WebKit.

## 0.2.0b1

First public beta, for field testing through a custom Marketplace/HACS repository.

- Included single-station dashboard card with yellow compartment shapes, availability icons, timestamp and help dialog.
- Included multi-station comparison card with independent availability and freshness per station.
- Automatic loading, card picker entries and visual editors; no separate frontend repository or manual resource configuration.
- Optional exact counts, light/dark themes, keyboard controls and responsive layouts.
- Stable discovery metadata keeps cards working after entity renames or language changes.
- HTTP serving, card logic, browser behavior and accessibility checks added to the existing HA integration tests.

The DHL endpoint remains an unofficial website interface. Long-running field validation and default catalog admission are not complete.

## 0.1.0b1

Local prototype: UI configuration, four compartment sensors, source timestamp, stale-data diagnostic, shared polling, configurable freshness threshold and unload cleanup. Not publicly released.
