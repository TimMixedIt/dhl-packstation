import { SIZES, language, pickerCard, escapeHTML as esc, relativeTimestamp, selectedStations, stations, status, text, validateConfig } from "./data.js";
import { styles } from "./styles.js";
import { chevron, helpDialog, locker, overviewView, singleView } from "./view.js";
import "./editor.js";
import "./tools.js";
import "./compact.js";
import "./insights.js";
import { sizeCheck } from "./size.js";
import { recommendationView, recommendStation } from "./planner.js";
import { splitStations, splitView } from "./split.js";
import { COPY, fitLabel, nextCollectionLabel, packageFit, quickStatus, stationAccess, weekdayLabel, windowRows } from "./station-view.js";

class PackstationCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._expanded = true;
    this._expandedStations = new Set();
    this._patternPreferences = new Map();
    this._planDemand = {};
    this._planMarkup = new WeakMap();
    this.shadowRoot.addEventListener("click", (event) => this._click(event));
    this.shadowRoot.addEventListener("packstation-add", (event) => {
      const field = this.shadowRoot.querySelector(`.local-plan input[name="${event.detail.size}"]`);
      if (!field) return;
      field.value = event.detail.count = Math.min(99, (Number(field.value) || 0) + 1);
      this._planDemand[event.detail.size] = event.detail.count;
      this._updateComparison();
    });
    this.shadowRoot.addEventListener("toggle", (event) => {
      const details = event.target;
      if (details.matches(".size-pattern")) {
        const { patternStation } = details.dataset;
        this._patternPreferences.set(patternStation, {
          ...this._patternPreferences.get(patternStation), open: details.open,
        });
      } else if (details.matches("details.card-disclosure")) this._expanded = details.open;
    }, true);
    this.shadowRoot.addEventListener("change", (event) => {
      const field = event.target;
      if (field.closest(".local-plan")) {
        if (SIZES.includes(field.name)) {
          const value = Math.max(0, Math.min(99, Number.parseInt(field.value, 10) || 0));
          this._planDemand[field.name] = value;
          field.value = value;
        } else if (field.name === "larger") this._planAllowLarger = field.checked;
        this._updateComparison();
        return;
      }
      const panel = field.closest(".size-pattern");
      if (!panel) return;
      const key = panel.dataset.patternStation;
      const preference = {
        open: panel.open,
        size: panel.querySelector('select[name="size"]').value,
        weekday: Number(panel.querySelector('select[name="weekday"]').value),
      };
      this._patternPreferences.set(key, preference);
      const station = this._items.find(item => item.id === key);
      panel.querySelector(".window-rows").innerHTML = windowRows(station, this._hass, preference);
    });
  }

  static getConfigElement() { return document.createElement("dhl-packstation-card-editor"); }
  connectedCallback() {
    if (this.overview && !this._accessTimer) {
      this._accessTimer = setInterval(() => {
        const now = new Date();
        this._tools?.refreshFit(now);
        this._updateComparison(now);
      }, 30_000);
    }
  }
  disconnectedCallback() {
    clearInterval(this._accessTimer);
    this._accessTimer = null;
  }
  static getStubConfig(hass) {
    const station = stations(hass)[0];
    return station ? { station: station.id } : {};
  }
  get overview() { return false; }
  getCardSize() { return this.overview ? 3 + (this._items?.length || 1) * 2 : 6; }
  getGridOptions() { return { columns: 12, rows: "auto", min_columns: 6 }; }

  setConfig(config) { this._config = validateConfig(config, this.overview); this._render(); }
  set hass(hass) { this._hass = hass; this._render(); }

  _updateSizeCheck() {
    const slot = this.shadowRoot.querySelector(".size-check-slot");
    if (slot) slot.replaceWith(this._sizeCheck ??= sizeCheck());
    if (this._sizeCheck?.isConnected) this._sizeCheck.update(this._hass, this.overview ? null : this._items[0]);
  }

  _click(event) {
    const button = event.target.closest?.("button[data-action]");
    if (!button) return;
    if (button.dataset.action === "favorites") {
      this._favoritesOnly = !this._favoritesOnly;
      this._storeFavorites();
      this._updateComparison();
    }
    if (button.dataset.action === "alternatives") {
      this._showAlternatives = !this._showAlternatives;
      this._updateComparison();
    }
    if (button.dataset.action === "station-details") {
      const { entity } = button.dataset;
      const open = !this._expandedStations.has(entity);
      if (open) this._expandedStations.add(entity);
      else this._expandedStations.delete(entity);
      this._showStationDetails(button, open);
    }
    if (button.dataset.action === "info") this.shadowRoot.querySelector("dialog").showModal();
    if (button.dataset.action === "close") this.shadowRoot.querySelector("dialog").close();
    if (button.dataset.action === "more-info" && button.dataset.entity) this.dispatchEvent(new CustomEvent("hass-more-info", {
      detail: { entityId: button.dataset.entity }, bubbles: true, composed: true,
    }));
  }

  _showStationDetails(button, open) {
    button.setAttribute("aria-expanded", String(open));
    this.shadowRoot.getElementById(button.getAttribute("aria-controls")).hidden = !open;
  }

  _render() {
    if (!this._config) return;
    // The native disclosure changes immediately, before its queued toggle event.
    this._expanded = this.shadowRoot.querySelector(".card-disclosure")?.open ?? this._expanded;
    const labels = text(this._hass), all = stations(this._hass, this.overview ? this._config.station_names : undefined);
    this._items = this.overview
      ? (this._config.stations?.length ? selectedStations(all, this._config.stations) : all)
      : all.filter((item) => item.id === (this._config.station || all[0]?.id));
    let body;
    if (!this._items.length) {
      const message = !this._hass ? labels.loading : all.length ? labels.missing : labels.empty;
      body = `<p class="empty-message" role="status">${esc(message)}</p>`;
    } else {
      body = this.overview ? overviewView(this._items, this._config, this._hass, this._patternPreferences) : singleView(this._items[0], this._config, this._hass, this._patternPreferences.get(this._items[0].id));
    }
    const title = this._config.title || (this.overview ? labels.overview : labels.free);
    const heading = this._config.show_title === false ? "" : `${locker}<span>${esc(title)}</span>`;
    const content = this._config.collapsible === false
      ? `${heading ? `<h2 class="card-heading">${heading}</h2>` : ""}${body}`
      : `<details class="card-disclosure" open><summary${heading ? "" : ` class="icon-only" aria-label="${esc(title)}"`}>${heading}${chevron}</summary>${body}</details>`;
    const html = `<style>${styles}</style><ha-card>${content}${helpDialog(this._hass)}</ha-card>`;
    if (this.overview) this._restoreFavorites();
    if (html === this._html) {
      this._tools?.update(this._hass, this._items, all, this._config);
      this._updateComparison();
      if (!this.overview) this._updateInsights();
      this._updateSizeCheck();
      return;
    }
    const dialogOpen = this.shadowRoot.querySelector("dialog")?.open;
    const previousFocus = this.shadowRoot.activeElement;
    const planFocus = previousFocus?.closest(".local-plan") ? previousFocus.name : null;
    const patternFocus = previousFocus?.closest(".size-pattern")?.dataset.patternStation;
    const summaryFocused = previousFocus?.tagName === "SUMMARY";
    const focused = previousFocus?.dataset;
    this._html = html;
    this.shadowRoot.innerHTML = html;
    const details = this.shadowRoot.querySelector(".card-disclosure");
    if (details) details.open = this._expanded;
    if (this.overview && this._hass && this._items.length) {
      // Restore disclosure state only for new DOM, independently of HA data updates.
      for (const button of this.shadowRoot.querySelectorAll(".station-toggle")) {
        if (this._expandedStations.has(button.dataset.entity)) this._showStationDetails(button, true);
      }
      if (!this._tools) {
        this._tools = document.createElement("dhl-packstation-tools");
        this._tools.addEventListener("packstation-demand", () => this._updateComparison());
      }
      this.shadowRoot.querySelector(".overview").prepend(this._tools);
      this._tools.update(this._hass, this._items, all, this._config);
      const local = this.shadowRoot.querySelector(".local-plan");
      if (local) {
        for (const size of SIZES) local.querySelector(`[name="${size}"]`).value = this._planDemand[size] ?? 0;
        local.querySelector('[name="larger"]').checked = Boolean(this._planAllowLarger);
      }
      this._updateComparison();
    }
    if (!this.overview) this._updateInsights();
    this._updateSizeCheck();
    if (previousFocus && previousFocus === this._sizeCheck) this._sizeCheck.restoreFocus();
    if (dialogOpen) this.shadowRoot.querySelector("dialog").showModal();
    else if (planFocus) this.shadowRoot.querySelector(`.local-plan [name="${planFocus}"]`)?.focus({ preventScroll: true });
    else if (patternFocus) {
      const panel = [...this.shadowRoot.querySelectorAll(".size-pattern")].find(node => node.dataset.patternStation === patternFocus);
      panel?.querySelector(summaryFocused ? "summary" : `select[name="${previousFocus.name}"]`)?.focus({ preventScroll: true });
    } else if (summaryFocused) details?.querySelector("summary")?.focus({ preventScroll: true });

    else if (focused?.action) {
      const button = [...this.shadowRoot.querySelectorAll("button")].find((item) => item.dataset.action === focused.action && item.dataset.entity === focused.entity);
      const target = focused.action === "alternatives" && button?.hidden
        ? this.shadowRoot.querySelector(".favorite-filter") : button;
      target?.focus({ preventScroll: true });
    }
  }

  _restoreFavorites() {
    if (!this._hass) return;
    const manualKey = this._config.favorites_filter_key;
    const profile = JSON.stringify([location.pathname, this._hass.user?.id ?? "", manualKey]);
    const configuration = manualKey ?? Object.keys(this._config).sort().map(key => [key, this._config[key]]);
    const key = `dhl-packstation:favorites-only:${profile}:${JSON.stringify(configuration)}`;
    if (key === this._favoritesKey) return;
    const sameCard = this._favoritesProfile === profile;
    this._favoritesKey = key;
    this._favoritesProfile = profile;
    if (sameCard) {
      this._storeFavorites();
      return;
    }
    this._favoritesOnly = false;
    this._showAlternatives = false;
    try {
      this._favoritesOnly = localStorage.getItem(key) === "1";
    } catch {
      // The filter remains usable if the browser blocks storage.
    }
  }

  _storeFavorites() {
    try {
      if (this._favoritesOnly) localStorage.setItem(this._favoritesKey, "1");
      else localStorage.removeItem(this._favoritesKey);
    } catch {
      // The filter remains usable if the browser blocks storage.
    }
  }

  _updateSchedules(now = new Date()) {
    if (!this.overview || (!this._config?.show_quick_status && !this._config?.show_access_hours && !this._config?.show_collection_times && !this._config?.relative_last_updated)) return;
    const labels = COPY[language(this._hass)];
    const dayLabel = weekdayLabel(this._hass);
    const stations = new Map(this._items.map(station => [station.id, station]));
    for (const button of this.shadowRoot.querySelectorAll(".station-toggle")) {
      const station = stations.get(button.dataset.entity);
      const accessLine = button.querySelector(".overview-access");
      const collectionLine = button.querySelector(".overview-collection");
      const relativeLine = button.querySelector(".overview-relative");
      const quickLine = button.querySelector(".station-quick");
      if (quickLine) {
        const { label, tone, kind } = quickStatus(station, this._hass, now);
        const duplicateAccess = kind === "access" && button.querySelector(".compare-label").hasAttribute("data-inline-access");
        this._setScheduleLine(quickLine, duplicateAccess ? "" : label);
        quickLine.classList.toggle("positive", tone === "positive");
        quickLine.classList.toggle("caution", tone === "caution");
      }
      if (accessLine) {
        const access = stationAccess(station, this._hass, now, true);
        this._setScheduleLine(accessLine, access.state === "unknown" ? "" : access.label);
        accessLine.classList.toggle("positive", ["always", "open"].includes(access.state));
        accessLine.classList.toggle("closed", access.state === "closed");
      }
      if (collectionLine) this._setScheduleLine(collectionLine, nextCollectionLabel(station, now, dayLabel, labels));
      if (relativeLine) {
        const state = status(station);
        const label = state === "stale" ? text(this._hass).staleShort :
          state === "offline" ? text(this._hass).offline : relativeTimestamp(station, this._hass, now);
        this._setScheduleLine(relativeLine, label, relativeLine.querySelector("span") ?? relativeLine);
      }
    }
  }

  _setScheduleLine(node, label, content = node) {
    if (content.textContent !== label) content.textContent = label;
    node.hidden = !label;
  }

  _updateComparison(now = new Date()) {
    const result = this.shadowRoot.querySelector(".compare-result");
    if (!result) return;
    const labels = COPY[language(this._hass)];
    const localPlan = this.shadowRoot.querySelector(".local-plan");
    const demand = localPlan ? this._planDemand : this._tools?.demand ?? {};
    const allowLarger = localPlan ? this._planAllowLarger : this._tools?.allowLarger;
    const requireAccess = !localPlan && this._tools?.requireAccess;
    const eligible = station => localPlan || this._tools?.includesStation(station.id);
    const filter = this.shadowRoot.querySelector(".favorite-filter");
    const favoritesOnly = Boolean(filter && this._favoritesOnly);
    filter?.setAttribute("aria-pressed", String(favoritesOnly));
    const alternatives = this.shadowRoot.querySelector(".alternatives-button");
    const focus = this.shadowRoot.activeElement;
    const rows = [...this.shadowRoot.querySelectorAll(".station")];
    const byId = new Map(rows.map(row => [row.querySelector(".station-toggle").dataset.entity, row]));
    const sorted = this._items.map(station => {
      const node = byId.get(station.id);
      const label = node.querySelector(".compare-label");
      const assignment = node.querySelector(".trip-assignment");
      const fit = eligible(station) ? packageFit(station, demand, allowLarger) : null;
      const access = fit?.state === "fits" ? stationAccess(station, this._hass, now) : null;
      const blocked = access && requireAccess && !["always", "open"].includes(access.state);
      label.className = `compare-label ${blocked ? "partial" : fit?.state ?? label.dataset.state}`;
      const separateAccess = this._config.show_access_hours && access && access.state !== "unknown";
      const inlineAccess = access && !separateAccess && (blocked || !this._config.show_access_hours);
      const fitText = blocked ? labels.fitButAccess : fitLabel(fit, labels, true);
      const text = inlineAccess ? `${fitText} · ${access.label}` : fit ? fitText : label.dataset.default;
      const closedInline = inlineAccess && access.state === "closed";
      if (label.textContent !== text || Boolean(label.firstElementChild) !== Boolean(closedInline)) {
        if (closedInline) {
          const accessText = document.createElement("span");
          accessText.className = "closed-access";
          accessText.textContent = access.label;
          label.replaceChildren(`${fitText} · `, accessText);
        } else {
          label.textContent = text;
        }
      }
      const hasInlineAccess = Boolean(inlineAccess && access.state !== "unknown");
      label.toggleAttribute("data-inline-access", hasInlineAccess);
      if (hasInlineAccess) label.title = labels.scheduleBasis;
      else label.removeAttribute("title");
      const substitutions = fit?.substitutions ?? [];
      assignment.hidden = !substitutions.length;
      assignment.textContent = substitutions.map(({ count, size, candidate }) =>
        labels.allocated(count, size.toUpperCase(), candidate.toUpperCase())).join(" · ");
      const rank = { always: 0, open: 0, unknown: 1, closed: 2 }[access?.state] ?? 3;
      return { node, rank, favorite: node.hasAttribute("data-favorite"), compared: Boolean(fit), fits: Boolean(access && !blocked) };
    }).sort((a, b) =>
      Number(b.compared) - Number(a.compared) || Number(b.fits) - Number(a.fits) || a.rank - b.rank);
    const canShowAlternatives = favoritesOnly
      && !sorted.some(item => item.favorite && item.fits)
      && sorted.some(item => !item.favorite && item.fits);
    if (!canShowAlternatives) this._showAlternatives = false;
    alternatives.hidden = !canShowAlternatives;
    alternatives.setAttribute("aria-expanded", String(Boolean(this._showAlternatives)));
    const caption = this._showAlternatives ? labels.hideAlternatives : labels.showAlternatives;
    if (alternatives.textContent !== caption) alternatives.textContent = caption;
    let matches = 0;
    let considered = 0;
    let hiddenMatches = 0;
    for (const { node, favorite, compared, fits } of sorted) {
      // Keep unsuccessful searches visible even when the station is not a favorite.
      const showSearchResult = compared && !fits;
      node.hidden = favoritesOnly && !favorite && !showSearchResult && !(this._showAlternatives && fits);
      if (compared) considered++;
      if (fits) {
        matches++;
        if (node.hidden) hiddenMatches++;
      }
    }
    if (sorted.some(({ node }, index) => node !== rows[index])) {
      let next = rows[0];
      for (const { node } of sorted) {
        if (node === next) next = next.nextElementSibling;
        else result.parentElement.insertBefore(node, next);
      }
    }
    if ((focus === alternatives && alternatives.hidden) || focus?.closest(".station")?.hidden) {
      (alternatives.hidden ? filter : alternatives)?.focus({ preventScroll: true });
    } else if (this.shadowRoot.activeElement !== focus) focus?.focus({ preventScroll: true });
    result.hidden = !considered;
    const summary = labels.matches(matches, considered);
    const label = hiddenMatches ? `${summary} · ${labels.matchesHidden(hiddenMatches)}` : summary;
    if (result.textContent !== label) result.textContent = label;
    this._updateSchedules(now);
    const visible = new Set(sorted.filter(({ node }) => !node.hidden).map(({ node }) => node.querySelector(".station-toggle").dataset.entity));
    const items = this._items.filter(station => eligible(station) && visible.has(station.id));
    this._updatePlans(items, demand, { allowLarger, requireAccess, hasMatch: matches > 0 }, now);
    this._updateInsights(now, demand, allowLarger);
  }

  _updatePlans(items, demand, options, now) {
    const recommendationBox = this.shadowRoot.querySelector(".recommendation");
    if (recommendationBox) {
      const favorites = new Set(this._config.favorite_stations ?? this._config.favorites);
      const recommendation = recommendStation(items, demand, { ...options, favorites }, this._hass, now);
      this._updatePlanBox(recommendationBox, recommendationView(recommendation, this._hass, this._config, now));
    }
    const splitBox = this.shadowRoot.querySelector(".split-suggestion");
    if (splitBox) {
      const alternative = options.hasMatch ? null : splitStations(items, demand, options, this._hass, now);
      this._updatePlanBox(splitBox, splitView(alternative, this._hass, this._config));
    }
  }

  _updatePlanBox(box, html) {
    if (this._planMarkup.get(box) !== html) {
      this._planMarkup.set(box, html);
      box.innerHTML = html;
    }
    box.hidden = !html;
  }

  _updateInsights(now = new Date(), demand = {}, allowLarger = false) {
    const slot = this.shadowRoot.querySelector(".insights-slot");
    if (!slot) return;
    this._insights ??= document.createElement("dhl-packstation-insights");
    if (this._insights.parentNode !== slot) slot.append(this._insights);
    this._insights.update(this._hass, this._items, this._config, demand, allowLarger, now);
  }
}

class PackstationOverviewCard extends PackstationCard {
  get overview() { return true; }
  static getStubConfig() { return {}; }
}

if (!customElements.get("dhl-packstation-card")) customElements.define("dhl-packstation-card", PackstationCard);
if (!customElements.get("dhl-packstation-overview-card")) customElements.define("dhl-packstation-overview-card", PackstationOverviewCard);
window.customCards = window.customCards || [];
for (const card of [
  pickerCard("dhl-packstation-card",
    ["DHL Packstation · Freie Fächer", "Eine Packstation mit S/M/L/XL im DHL-Stil."],
    ["DHL Packstation · Free compartments", "One Packstation with S/M/L/XL in DHL style."]),
  pickerCard("dhl-packstation-overview-card",
    ["DHL Packstation · Mehrere Stationen", "Freie Fächer mehrerer Packstationen vergleichen."],
    ["DHL Packstation · Multiple stations", "Compare free compartments across Packstations."]),
]) {
  if (!window.customCards.some((item) => item.type === card.type)) window.customCards.push(card);
}
