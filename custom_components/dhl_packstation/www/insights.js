import { SIZES, escapeHTML as esc, language } from "./data.js";
import { hasDemand, historicRates, nextDropoffTimes, planningStationName } from "./planner.js";
import { weekdayLabel } from "./station-view.js";

const COPY = {
  de: {
    heatmap: "Typische Verfügbarkeit", station: "Station", size: "Fachgröße", count: "Benötigte Fächer",
    hour: "Zeit", unknown: "Zu wenige Messungen", best: "Beste Abgabezeiten", today: "Heute", tomorrow: "Morgen",
    historical: "Historische Trefferquote aus eigenen Messungen der letzten 8 Wochen. Mindestens 3 beobachtete Tage pro Zeitfenster.",
    sample: (percent, days) => `${percent} % · ${days} beobachtete Tage`,
    demand: "Pakete nach Fachgröße", empty: "Gib ein, wie viele Pakete du abgeben möchtest.",
    noTimes: "Keine passenden Zeitfenster für heute oder morgen ermittelt.",
    larger: "Größere Fächer erlauben", schedule: "Bekannte Zugangszeiten werden berücksichtigt. Zeitangaben für Deutschland.",
  },
  en: {
    heatmap: "Typical availability", station: "Station", size: "Compartment size", count: "Compartments needed",
    hour: "Time", unknown: "Too few observations", best: "Best drop-off times", today: "Today", tomorrow: "Tomorrow",
    historical: "Historical match rate from local observations over the last 8 weeks. At least 3 observed dates per time window.",
    sample: (percent, days) => `${percent}% · ${days} observed dates`,
    demand: "Packages by compartment size", empty: "Enter the packages you want to drop off.",
    noTimes: "No matching time windows found for today or tomorrow.",
    larger: "Allow larger compartments", schedule: "Known access hours are taken into account. Times are local to Germany.",
  },
};

const hours = start => [start, start + 2].map(hour => String(hour).padStart(2, "0")).join("–");
const validCount = value => Math.max(0, Math.min(99, Number.parseInt(value, 10) || 0));
const styles = `
  :host { display:block; min-width:0; }
  details { margin:12px 0; border:1px solid var(--divider-color,#777); border-radius:12px; padding:9px 10px 11px; }
  summary { cursor:pointer; padding:4px 0; font-weight:650; }
  label { display:grid; gap:4px; font-size:12px; min-width:0; }
  input,select { color:var(--primary-text-color); background:var(--secondary-background-color,var(--card-background-color,#eee)); font:inherit; border:1px solid var(--divider-color,#888); border-radius:6px; min-width:0; max-width:100%; min-height:32px; box-sizing:border-box; padding:3px 4px; }
  .controls { display:grid; grid-template-columns:minmax(0,2fr) minmax(0,1fr) minmax(0,1fr); gap:7px; margin:9px 0; }
  .heatmap { width:100%; table-layout:fixed; border-spacing:2px; font-size:clamp(9px,3cqw,12px); font-variant-numeric:tabular-nums; }
  .heatmap th:first-child { width:36px; }
  .heatmap tbody th { white-space:nowrap; font-weight:500; text-align:start; }
  .heatmap td { border-radius:4px; text-align:center; font-weight:700; padding-block:4px; white-space:nowrap; }
  .high { background:#294831; color:#d5f7c4; }
  .middle { background:#59421c; color:#ffe19b; }
  .low { background:#522f37; color:#ffd2d4; }
  .missing { background:var(--secondary-background-color,#ddd); color:var(--secondary-text-color,#777); }
  .note { color:var(--secondary-text-color,#777); font-size:12px; margin:8px 0 0; }
  .results { list-style:none; padding:0; margin:7px 0; }
  .results li { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:0 6px; border-bottom:1px solid var(--divider-color,#777); padding:7px 0; font-size:13px; overflow-wrap:anywhere; }
  .results small { color:var(--secondary-text-color,#777); }
  .amounts { border:0; padding:0; margin:8px 0; }
  .amounts legend { font-size:12px; margin-bottom:5px; }
  .amounts div { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:6px; }
  .checkbox { display:flex; align-items:center; gap:5px; }
  .request { font-size:13px; margin:5px 0; }
`;

function heatmap(station, hass, size, amount, labels) {
  const values = new Map(historicRates(station, { [size]: amount }, false).map(rate => [
    `${rate.weekday}-${rate.start}`, rate,
  ]));
  if (!values.size) return `<p class="note">${labels.unknown}</p>`;
  const day = weekdayLabel(hass);
  return `<table class="heatmap" aria-label="${labels.heatmap}"><thead><tr><th scope="col">${labels.hour}</th>${
    Array.from({ length: 7 }, (_, index) => `<th scope="col">${esc(day(index))}</th>`).join("")
  }</tr></thead><tbody>${Array.from({ length: 12 }, (_, slot) => {
    const start = slot * 2;
    return `<tr><th scope="row">${hours(start)}</th>${Array.from({ length: 7 }, (_, weekday) => {
      const rate = values.get(`${weekday}-${start}`);
      if (!rate) return `<td class="missing" aria-label="${labels.unknown}">–</td>`;
      const { percent, days } = rate;
      const hint = esc(labels.sample(percent, days));
      const tone = percent >= 70 ? "high" : percent >= 40 ? "middle" : "low";
      return `<td class="${tone}" title="${hint}" aria-label="${hint}">${percent}%</td>`;
    }).join("")}</tr>`;
  }).join("")}</tbody></table>`;
}

class PackstationInsights extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._size = "m";
    this._amount = 1;
    this._ownDemand = {};
    this.shadowRoot.addEventListener("toggle", ({ target }) => {
      if (target.open && target.matches("#heat, #times") && !target.hasAttribute("data-rendered")) this._render();
    }, true);
    this.shadowRoot.addEventListener("change", event => {
      const field = event.target;
      if (field.name === "station") this._station = field.value;
      if (field.name === "size") this._size = field.value;
      if (field.name === "amount") this._amount = Math.max(1, validCount(field.value));
      if (field.name === "larger") this._ownAllowLarger = field.checked;
      if (SIZES.includes(field.name)) this._ownDemand[field.name] = validCount(field.value);
      this._render();
    });
  }

  update(hass, items, config, demand, allowLarger, now) {
    Object.assign(this, { _hass: hass, _items: items, _config: config, _demand: demand, _allowLarger: allowLarger, _now: now });
    this._render();
  }

  _render() {
    if (!this._items.length) return;
    const labels = COPY[language(this._hass)];
    const station = this._items.find(item => item.id === this._station) ?? this._items[0];
    const external = hasDemand(this._demand);
    const demand = external ? this._demand : this._ownDemand;
    const allowLarger = external ? this._allowLarger : Boolean(this._ownAllowLarger);
    const heatOpen = this.shadowRoot.getElementById("heat")?.open;
    const timesOpen = this.shadowRoot.getElementById("times")?.open;
    const heatBody = this._config.show_availability_heatmap && heatOpen ? `
        <div class="controls">
          <label>${labels.station}<select name="station">${this._items.map(item => `<option value="${esc(item.id)}" ${item.id === station.id ? "selected" : ""}>${esc(planningStationName(item))}</option>`).join("")}</select></label>
          <label>${labels.size}<select name="size">${SIZES.map(size => `<option value="${size}" ${size === this._size ? "selected" : ""}>${size.toUpperCase()}</option>`).join("")}</select></label>
          <label>${labels.count}<input type="number" name="amount" min="1" max="99" value="${this._amount}"></label>
        </div>
        ${heatmap(station, this._hass, this._size, this._amount, labels)}
        <p class="note">${labels.historical}</p>` : "";
    const timesBody = this._config.show_best_dropoff_times && timesOpen ? `
        ${external ? `<p class="request">${SIZES.filter(size => demand[size] > 0).map(size => `${demand[size]}× ${size.toUpperCase()}`).join(" · ")}</p>` : `
          <fieldset class="amounts"><legend>${labels.demand}</legend><div>${SIZES.map(size => `<label>${size.toUpperCase()}<input name="${size}" type="number" min="0" max="99" value="${demand[size] || 0}"></label>`).join("")}</div></fieldset>
          <label class="checkbox"><input type="checkbox" name="larger" ${allowLarger ? "checked" : ""}>${labels.larger}</label>`}
        ${this._dropoffView(demand, allowLarger, labels)}
        <p class="note">${labels.historical} ${labels.schedule}</p>` : "";
    const html = `<style>${styles}</style>${this._config.show_availability_heatmap ? `
      <details id="heat" ${heatOpen ? "open data-rendered" : ""}><summary>${labels.heatmap}</summary>${heatBody}</details>` : ""}
      ${this._config.show_best_dropoff_times ? `
      <details id="times" ${timesOpen ? "open data-rendered" : ""}><summary>${labels.best}</summary>${timesBody}</details>` : ""}`;
    if (html === this._html) return;
    const focus = this.shadowRoot.activeElement;
    const section = focus?.closest("details")?.id;
    this._html = html;
    this.shadowRoot.innerHTML = html;
    if (section) {
      const selector = focus.name ? `[name="${focus.name}"]` : "summary";
      this.shadowRoot.getElementById(section)?.querySelector(selector)?.focus({ preventScroll: true });
    }
  }

  _dropoffView(demand, allowLarger, labels) {
    if (!hasDemand(demand)) return `<p class="note">${labels.empty}</p>`;
    const rates = nextDropoffTimes(this._items, demand, { allowLarger }, this._now);
    if (!rates.length) return `<p class="note">${labels.noTimes}</p>`;
    return `<ul class="results">${rates.map(({ offset, start, station, percent, days }) => `<li>
      <strong>${offset ? labels.tomorrow : labels.today} · ${hours(start)}</strong><strong>${percent}%</strong>
      <span>${esc(planningStationName(station))}</span><small>${esc(labels.sample(percent, days).split(" · ")[1])}</small>
    </li>`).join("")}</ul>`;
  }
}

if (!customElements.get("dhl-packstation-insights")) customElements.define("dhl-packstation-insights", PackstationInsights);
