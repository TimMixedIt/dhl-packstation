import {
  pickerCard,
  SIZES, availableCount, escapeHTML as esc, language, selectedStations,
  stationName, stations, status, text, validateConfig,
} from "./data.js";
import { COPY, directions, isStationOutOfOperation, packageFit, stationAccess } from "./station-view.js";

const copy = {
  de: {
    compact: "Kompakte Stationen", delivery: "Abgabe-Kachel", total: "Gesamt",
    details: "Stationsdetails", unavailable: "Daten fehlen oder sind veraltet",
    fits: "Alle Pakete passen", short: "Zu wenige passende Fächer",
    demand: "Pakete nach Fachgröße", larger: "Größere Fächer erlauben",
    show: "Details anzeigen", station: "Station", selection: "Stationen auswählen",
    all: "Ohne Auswahl werden alle Stationen angezeigt.", title: "Titel",
    count: "Freie Fächer", noDemand: "Im Karteneditor Paketgrößen eintragen",
  },
  en: {
    compact: "Compact stations", delivery: "Delivery tile", total: "Total",
    details: "Station details", unavailable: "Data missing or stale",
    fits: "All packages fit", short: "Not enough suitable compartments",
    demand: "Packages by size", larger: "Allow larger compartments",
    show: "Show details", station: "Station", selection: "Select stations",
    all: "Leave empty to show all stations.", title: "Title",
    count: "Free compartments", noDemand: "Set package sizes in the card editor",
  },
};

const style = `
  :host{display:block;container-type:inline-size;color:var(--primary-text-color);font-family:inherit}
  ha-card{display:block;padding:16px;box-sizing:border-box;background:var(--ha-card-background,var(--card-background-color,#191919));border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color,#444));border-radius:var(--ha-card-border-radius,12px)}
  h2{font-size:20px;line-height:1.3;margin:0 0 12px;font-weight:600}
  h3{font-size:17px;margin:0;font-weight:600}
  .muted{color:var(--secondary-text-color);font-size:12px}
  .row{display:grid;grid-template-columns:minmax(0,1fr) repeat(4,minmax(24px,36px));gap:5px;align-items:center}
  .header{font-size:12px;color:var(--secondary-text-color);margin-bottom:5px}
  .header span:not(:first-child){text-align:center}
  .station{border-top:1px solid var(--divider-color,#7775);padding:10px 0}
  summary{cursor:pointer;list-style:none}summary::-webkit-details-marker{display:none}
  .name{font-size:14px;font-weight:600;overflow-wrap:anywhere}
  .outage{display:block;color:var(--error-color,#b14650);font-size:12px}
  .count{display:grid;place-items:center;min-height:30px;border-radius:6px;font-size:13px;font-weight:650;background:var(--secondary-background-color,#8882);font-variant-numeric:tabular-nums}
  .free{background:#ffd63e;color:#211b06}
  .detail{padding:9px 0 0;font-size:13px;overflow-wrap:anywhere}
  .metric{font-size:30px;font-weight:650;line-height:1.1;margin:7px 0}
  .sizes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin:10px 0}
  .size{display:grid;gap:3px;text-align:center;padding:7px 2px;background:var(--secondary-background-color,#8882);border-radius:8px}
  .size b{font-size:19px}
  .fit{padding:8px 10px;border-radius:8px;background:var(--secondary-background-color,#8882);font-size:13px;margin:10px 0}
  .fit.good{color:var(--success-color,#558b2f)}.fit.bad{color:var(--warning-color,#b47700)}
  .directions{display:flex;flex-wrap:wrap;gap:4px 10px;margin-top:4px}
  a{color:var(--primary-color,#03a9f4)}
  button,select,input{font:inherit;color:inherit}
  button:focus-visible,summary:focus-visible{outline:2px solid var(--primary-color,#03a9f4);outline-offset:3px}
  @container(max-width:300px){ha-card{padding:10px}.row{gap:3px;grid-template-columns:minmax(0,1fr) repeat(4,minmax(20px,29px))}}
`;

function label(station) {
  return `${stationName(station)} · ${station.meta.location_name || station.meta.city || ""}`.replace(/ · $/, "");
}

function quantity(station, size) {
  return availableCount(station, size);
}

function tile(value) {
  return `<span class="count ${value > 0 ? "free" : ""}">${value ?? "–"}</span>`;
}

function total(station) {
  const values = SIZES.map(size => quantity(station, size));
  return values.some(value => value === null) ? null : values.reduce((sum, value) => sum + value, 0);
}

function details(station, hass, labels) {
  const access = stationAccess(station, hass, new Date(), true);
  const address = [station.meta.address, station.meta.postal_code, station.meta.city].filter(Boolean).join(" · ");
  return `<div class="detail">${address ? `<div>${esc(address)}</div>` : ""}
    <div class="muted">${esc(access.label)}</div>
    ${directions(station, hass)}</div>`;
}

class CompactCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._open = new Set();
  }

  static getConfigElement() { return document.createElement("dhl-packstation-compact-editor"); }
  static getStubConfig(hass) {
    const first = stations(hass)[0];
    return this.prototype.single && first ? { station: first.id } : {};
  }
  get single() { return false; }
  setConfig(config) {
    this._config = validateConfig(config, !this.single);
    if (config.packages !== undefined && (!config.packages || typeof config.packages !== "object" ||
        Array.isArray(config.packages) || Object.entries(config.packages).some(([size, value]) =>
          !SIZES.includes(size) || !Number.isInteger(value) || value < 0 || value > 100))) {
      throw new Error("packages must contain integer counts from 0 to 100 for s, m, l or xl");
    }
    if (config.allow_larger !== undefined && typeof config.allow_larger !== "boolean") {
      throw new Error("allow_larger must be true or false");
    }
    this.render();
  }
  set hass(hass) { this._hass = hass; this.render(); }
  getCardSize() { return this.single ? 3 : 2 + (this._config?.stations?.length || 2); }
  getGridOptions() { return { columns: 12, rows: "auto", min_columns: 6 }; }

  render() {
    if (!this._config) return;
    const labels = text(this._hass), words = copy[language(this._hass)];
    const all = stations(this._hass, this._config.station_names);
    const items = this.single
      ? all.filter(station => station.id === (this._config.station || all[0]?.id))
      : this._config.stations?.length ? selectedStations(all, this._config.stations) : all;
    for (const element of this.shadowRoot.querySelectorAll("details[data-id]")) {
      if (element.open) this._open.add(element.dataset.id);
      else this._open.delete(element.dataset.id);
    }
    const title = this._config.title || (this.single ? words.delivery : words.compact);
    const outageLabel = COPY[language(this._hass)].out_of_operation;
    let content = "";
    if (!items.length) {
      content = `<p class="muted" role="status">${esc(!this._hass ? labels.loading : all.length ? labels.missing : labels.empty)}</p>`;
    } else if (this.single) {
      const station = items[0], free = total(station);
      const demand = Object.fromEntries(SIZES.map(size => [size, this._config.packages?.[size] || 0]));
      const hasDemand = Object.values(demand).some(Boolean);
      const fit = hasDemand ? packageFit(station, demand, this._config.allow_larger ?? false) : null;
      const outage = isStationOutOfOperation(station);
      const fitText = outage ? outageLabel
        : fit?.state === "fits" ? words.fits : fit?.state === "noData" ? words.unavailable : words.short;
      content = `<h3>${esc(station.customName || label(station))}</h3>
        <div class="metric">${free ?? "–"}</div><div class="muted">${esc(words.count)}</div>
        <div class="sizes">${SIZES.map(size => {
          const value = quantity(station, size);
          return `<div class="size"><span class="muted">${size.toUpperCase()}</span><b>${value ?? "–"}</b></div>`;
        }).join("")}</div>
        ${fit || outage ? `<div class="fit ${fit?.state === "fits" ? "good" : "bad"}">${esc(fitText)}</div>` : ""}
        <details data-id="${esc(station.id)}" ${this._open.has(station.id) ? "open" : ""}>
          <summary class="muted">${esc(words.details)}</summary>${details(station, this._hass, words)}
        </details>`;
    } else {
      content = `<div class="row header"><span>${esc(words.station)}</span>${SIZES.map(size => `<span>${size.toUpperCase()}</span>`).join("")}</div>
        ${items.map(station => `<details class="station" data-id="${esc(station.id)}" ${this._open.has(station.id) ? "open" : ""}>
          <summary class="row"><span class="name">${esc(station.customName || label(station))}${isStationOutOfOperation(station) ? `<small class="outage">${esc(outageLabel)}</small>` : ""}</span>
            ${SIZES.map(size => tile(quantity(station, size))).join("")}</summary>
          ${details(station, this._hass, words)}</details>`).join("")}`;
    }
    const html = `<style>${style}</style><ha-card><h2>${esc(title)}</h2>${content}</ha-card>`;
    if (html !== this._html) {
      const focused = this.shadowRoot.activeElement;
      const focusedId = focused?.closest("details[data-id]")?.dataset.id;
      const focusSummary = focused?.tagName === "SUMMARY";
      this._html = html;
      this.shadowRoot.innerHTML = html;
      if (focusedId && focusSummary) {
        const panel = [...this.shadowRoot.querySelectorAll("details[data-id]")]
          .find(element => element.dataset.id === focusedId);
        panel?.querySelector("summary")?.focus({ preventScroll: true });
      }
    }
  }
}

class DeliveryCard extends CompactCard {
  get single() { return true; }
}

class CompactEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.addEventListener("change", event => this.change(event.target));
  }

  setConfig(config) { this._config = { ...config }; this.render(); }
  set hass(hass) {
    this._hass = hass;
    // Keep an editor field intact while the dashboard receives state updates.
    if (!this.shadowRoot.activeElement) this.render();
  }

  change(input) {
    const config = { ...this._config };
    if (input.name === "title") config.title = input.value;
    if (input.name === "station") config.station = input.value;
    if (input.name === "stations") {
      const selection = new Set(config.stations ?? []);
      if (input.checked) selection.add(input.value);
      else selection.delete(input.value);
      config.stations = [...selection];
    }
    if (input.name === "allow_larger") config.allow_larger = input.checked;
    if (SIZES.includes(input.name)) {
      const value = Number(input.value);
      if (!Number.isInteger(value) || value < 0 || value > 100) {
        input.value = String(config.packages?.[input.name] ?? 0);
        return;
      }
      config.packages = { ...config.packages, [input.name]: value };
    }
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", {
      detail: { config }, bubbles: true, composed: true,
    }));
  }

  render() {
    if (!this._config || !this._hass) return;
    const words = copy[language(this._hass)];
    const all = stations(this._hass);
    const single = this._config.type === "custom:dhl-packstation-delivery-card";
    const selected = new Set(this._config.stations ?? []);
    const choices = single
      ? `<label>${esc(words.station)}<select name="station">
          ${all.map(station => `<option value="${esc(station.id)}" ${(this._config.station || all[0]?.id) === station.id ? "selected" : ""}>${esc(label(station))}</option>`).join("")}
        </select></label>`
      : `<fieldset><legend>${esc(words.selection)}</legend>
          ${all.map(station => `<label class="check"><input type="checkbox" name="stations" value="${esc(station.id)}" ${selected.has(station.id) ? "checked" : ""}>${esc(label(station))}</label>`).join("")}
          <small>${esc(words.all)}</small></fieldset>`;
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;container-type:inline-size;color:var(--primary-text-color);font-family:inherit}
      label{display:grid;gap:5px;margin:9px 0}
      input,select{box-sizing:border-box;font:inherit;color:inherit;background:var(--card-background-color);border:1px solid var(--divider-color,#888);border-radius:6px;padding:8px;min-height:40px;width:100%}
      fieldset{border:1px solid var(--divider-color,#888);border-radius:8px;margin:12px 0;min-width:0}
      .check{display:flex;align-items:center;gap:8px;min-height:38px}
      .check input{width:20px;min-height:20px}
      .sizes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
      small{color:var(--secondary-text-color)}
      </style><label>${esc(words.title)}<input name="title" value="${esc(this._config.title ?? "")}"></label>
      ${choices}
      ${single ? `<fieldset><legend>${esc(words.demand)}</legend><div class="sizes">
        ${SIZES.map(size => `<label>${size.toUpperCase()}<input name="${size}" type="number" min="0" max="100" step="1" value="${this._config.packages?.[size] ?? 0}"></label>`).join("")}
        </div><label class="check"><input name="allow_larger" type="checkbox" ${this._config.allow_larger ? "checked" : ""}>${esc(words.larger)}</label></fieldset>` : ""}`;
  }
}

if (!customElements.get("dhl-packstation-compact-editor")) customElements.define("dhl-packstation-compact-editor", CompactEditor);
if (!customElements.get("dhl-packstation-compact-card")) customElements.define("dhl-packstation-compact-card", CompactCard);
if (!customElements.get("dhl-packstation-delivery-card")) customElements.define("dhl-packstation-delivery-card", DeliveryCard);
window.customCards = window.customCards || [];
for (const card of [
  pickerCard("dhl-packstation-compact-card",
    ["DHL Packstation · Kompakte Stationen", "Fachzahlen mehrerer Stationen auf kleinem Raum."],
    ["DHL Packstation · Compact stations", "Compartment counts of several stations in little space."]),
  pickerCard("dhl-packstation-delivery-card",
    ["DHL Packstation · Abgabe-Kachel", "Fachzahlen und optionaler Paketvergleich einer Station."],
    ["DHL Packstation · Drop-off tile", "Counts and an optional parcel check for one station."]),
]) {
  if (!window.customCards.some(item => item.type === card.type)) window.customCards.push(card);
}
