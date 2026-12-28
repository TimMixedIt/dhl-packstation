import { SIZES, availableCount, escapeHTML as esc, language } from "./data.js";

// Usable space per compartment in cm, longest side first. DHL publishes only the overall
// limits (75 x 60 x 40). S to L use the smaller of paketda.de's measurements for the two
// locker models, so a match errs on the safe side. XL is DHL's limit.
export const COMPARTMENT_LIMITS = { s: [60, 43, 7.5], m: [60, 43, 17], l: [60, 43, 37], xl: [75, 60, 40] };
const MINIMUM = [15, 11, 1];

export function parseLength(value) {
  const text = String(value ?? "").trim().replace(",", ".");
  return /^(\d+(\.\d*)?|\.\d+)$/.test(text) && Number(text) > 0 ? Number(text) : null;
}

const fits = (sides, limits) => sides.every((side, index) => side <= limits[index]);

/** Return the smallest compartment for a parcel in any orientation. */
export function compartmentFor(dimensions) {
  if (dimensions.length !== 3 || dimensions.some(side => !(side > 0))) return null;
  const sides = [...dimensions].sort((a, b) => b - a);
  return {
    size: SIZES.find(size => fits(sides, COMPARTMENT_LIMITS[size])) ?? null,
    belowMinimum: !fits(MINIMUM, sides),
  };
}

const COPY = {
  de: {
    title: "Passt mein Paket?", fields: ["Länge", "Breite", "Höhe"],
    result: size => `Passt ins Fach ${size}.`, tooLarge: "Zu groß für die Packstation (höchstens 75 × 60 × 40 cm).",
    small: "Kleiner als das Mindestmaß für Sendungen (15 × 11 × 1 cm).",
    add: size => `Als ${size}-Paket hinzufügen`, added: (size, count) => `Hinzugefügt. Jetzt ${count}× ${size}.`,
    free: (count, size) => `Hier gerade ${count} ${size}-Fächer frei.`,
    larger: (size, other, count) => `${size} ist hier belegt, aber ${count} ${other}-Fächer sind frei.`,
    full: size => `Hier ist gerade kein Fach ab Größe ${size} frei.`,
    hint: "Außenmaße in cm. Richtwerte aus Nachmessungen, die Fächer können je nach Automat abweichen. Höchstgewicht 31,5 kg.",
  },
  en: {
    title: "Will my parcel fit?", fields: ["Length", "Width", "Height"],
    result: size => `Fits a size ${size} compartment.`, tooLarge: "Too large for a Packstation (75 × 60 × 40 cm at most).",
    small: "Smaller than the minimum shipment size (15 × 11 × 1 cm).",
    add: size => `Add as ${size} parcel`, added: (size, count) => `Added. Now ${count}× ${size}.`,
    free: (count, size) => `Free here now in size ${size}: ${count}.`,
    larger: (size, other, count) => `Size ${size} is full here. Free in size ${other}: ${count}.`,
    full: size => `No compartment of size ${size} or larger is free here now.`,
    hint: "Outer dimensions in cm. Guide values from third-party measurements; lockers can differ. Maximum weight 31.5 kg.",
  },
};

const styles = `<style>
  :host { display:block; color:var(--primary-text-color,#222); font:inherit; }
  summary { min-height:44px; display:flex; align-items:center; gap:6px; cursor:pointer; font-size:13px; font-weight:650; }
  summary::before { content:"▸"; color:var(--secondary-text-color,#666); }
  details[open] summary::before { content:"▾"; }
  .fields { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px; }
  label { display:grid; gap:4px; text-align:center; font-size:12px; font-weight:650; }
  input { box-sizing:border-box; width:100%; min-width:0; min-height:44px; padding:6px; text-align:center; font:inherit; font-size:16px; color:inherit; background:var(--card-background-color,#fff); border:1px solid var(--divider-color,#888); border-radius:8px; }
  p { margin:6px 0 0; font-size:13px; }
  p:empty { display:none; }
  .size-result { font-weight:700; }
  .size-hint { color:var(--secondary-text-color,#666); font-size:12px; }
  button { min-height:44px; margin-top:8px; padding:6px 14px; font:inherit; font-size:13px; font-weight:700; color:inherit; background:var(--card-background-color,#fff); border:1px solid var(--divider-color,#888); border-radius:8px; cursor:pointer; }
  [hidden] { display:none !important; }
  :focus-visible { outline:2px solid var(--primary-color,#03a9f4); outline-offset:2px; }
</style>`;

/** Lives in its own shadow root, so typing never touches or submits the surrounding form. */
class PackstationSizeCheck extends (globalThis.HTMLElement ?? class {}) {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.addEventListener("input", () => {
      this._added = "";
      this._update();
    });
    this.shadowRoot.addEventListener("focusin", event => { this._focused = event.target; });
    this.shadowRoot.addEventListener("click", event => {
      if (!event.target.closest("button")) return;
      const size = this._match?.size;
      if (!size) return;
      const detail = { size, count: null };
      this.dispatchEvent(new CustomEvent("packstation-add", { detail, bubbles: true }));
      if (detail.count !== null) this._added = COPY[this._language].added(size.toUpperCase(), detail.count);
      this._update();
    });
  }

  /** `station` shows its free compartments; without it the result can be added to a request. */
  update(hass, station = null) {
    this._station = station;
    const lang = language(hass);
    if (lang !== this._language) {
      const open = this.shadowRoot.querySelector("details")?.open;
      const values = [...this.shadowRoot.querySelectorAll("input")].map(input => input.value);
      const labels = COPY[this._language = lang];
      this.shadowRoot.innerHTML = `${styles}<details ${open ? "open" : ""}><summary>${esc(labels.title)}</summary>
        <div class="fields">${labels.fields.map((name, index) => `<label>${esc(name)}<input inputmode="decimal" autocomplete="off" value="${esc(values[index] ?? "")}"></label>`).join("")}</div>
        <p class="size-result" role="status"></p><p class="size-availability"></p><p class="size-note"></p>
        <button type="button" hidden></button><p class="size-added" role="status"></p>
        <p class="size-hint">${esc(labels.hint)}</p></details>`;
      this._added = "";
    }
    this._update();
  }

  restoreFocus() { this._focused?.focus({ preventScroll: true }); }

  _update() {
    const labels = COPY[this._language];
    const match = this._match = compartmentFor([...this.shadowRoot.querySelectorAll("input")].map(input => parseLength(input.value)));
    const size = match?.size, name = size?.toUpperCase();
    const set = (selector, value) => {
      const element = this.shadowRoot.querySelector(selector);
      if (element.textContent !== value) element.textContent = value;
    };
    set(".size-result", !match ? "" : size ? labels.result(name) : labels.tooLarge);
    set(".size-note", match?.belowMinimum ? labels.small : "");
    set(".size-availability", size && this._station ? this._availability(labels, size) : "");
    set(".size-added", this._added ?? "");
    const button = this.shadowRoot.querySelector("button");
    button.hidden = !size || Boolean(this._station);
    if (size) button.textContent = labels.add(name);
  }

  _availability(labels, size) {
    const counts = SIZES.slice(SIZES.indexOf(size)).map(candidate => [candidate.toUpperCase(), availableCount(this._station, candidate)]);
    const [[name, own]] = counts;
    if (own > 0) return labels.free(own, name);
    const larger = counts.find(([, count]) => count > 0);
    if (larger) return labels.larger(name, ...larger);
    return counts.every(([, count]) => count === 0) ? labels.full(name) : "";
  }
}

if (globalThis.customElements && !customElements.get("dhl-packstation-size-check")) customElements.define("dhl-packstation-size-check", PackstationSizeCheck);

export function sizeCheck() {
  return document.createElement("dhl-packstation-size-check");
}
