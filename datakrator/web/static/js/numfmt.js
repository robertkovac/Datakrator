// Display of numbers, dates and timestamps in the data grids (File ▸ Settings ▸ Data display).
// Pure functions – unit tested in tests/js/numfmt.test.mjs. Only the display changes: editing, copying, sorting and
// filtering keep working with the values themselves.

export const DEFAULT_DISPLAY = {
  intGroup: false,          // whole numbers: thousands separator
  intThousandSep: ".",      //   its character: "." "," " " (space) "'"
  decGroup: false,          // decimal numbers: thousands separator
  decThousandSep: ",",      //   its character
  decimalSep: ".",          //   decimal separator: "." ","
  decimals: "scale",        // "scale" = as the column type says (else as needed), or a fixed number 0…8
  dateFmt: "yyyy-mm-dd",
  tsFmt: "yyyy-mm-dd hh:nn:ss",
};

export const DATE_PRESETS = ["dd.mm.yyyy", "d.m.yyyy", "dd. mm. yyyy", "d. m. yyyy", "dd.mm.yy", "yyyy-mm-dd", "dd/mm/yyyy", "mm/dd/yyyy", "dd-mm-yyyy", "yyyy.mm.dd"];
export const TS_PRESETS = ["dd.mm.yyyy hh:nn:ss", "dd.mm.yyyy hh:nn", "d.m.yyyy hh:nn:ss", "d.m.yyyy hh:nn", "dd. mm. yyyy hh:nn:ss",
  "dd.mm.yy hh:nn", "yyyy-mm-dd hh:nn:ss", "yyyy-mm-dd hh:nn", "yyyy-mm-dd hh:nn:ss.fff", "dd/mm/yyyy hh:nn:ss", "mm/dd/yyyy hh:nn:ss"];

const group = (digits, sep) => (sep ? digits.replace(/\B(?=(\d{3})+(?!\d))/g, sep) : digits);

/**
 * number for display. scale: 0 = whole-number column, n = decimal places of the column type, -1 / undefined = unknown
 */
export function formatNumber(v, scale, ds = DEFAULT_DISPLAY) {
  if (typeof v !== "number" || !isFinite(v)) return v === null || v === undefined ? "" : String(v);
  const whole = scale === 0 || ((scale === undefined || scale === null) && Number.isInteger(v));
  let s;
  if (whole && Number.isInteger(v)) {
    s = String(Math.abs(v));
    return (v < 0 ? "-" : "") + group(s, ds.intGroup ? (ds.intThousandSep ?? ds.thousandSep ?? ".") : "");
  }
  const fixed = ds.decimals === "scale" || ds.decimals === undefined || ds.decimals === null || ds.decimals === ""
    ? (scale > 0 ? scale : null) : Number(ds.decimals);
  if (fixed === null) {
    s = String(Math.abs(parseFloat(v.toPrecision(15))));
    if (/e/i.test(s)) return String(v);
  } else {
    s = Math.abs(v).toFixed(Math.min(20, Math.max(0, fixed)));
  }
  const neg = v < 0 && /[1-9]/.test(s);
  const [ip, fp] = s.split(".");
  return (neg ? "-" : "") + group(ip, ds.decGroup ? (ds.decThousandSep ?? ds.thousandSep ?? ",") : "") + (fp !== undefined && fp !== "" ? (ds.decimalSep || ".") + fp : "");
}

/** "2024-03-07", "2024-03-07 09:05:01.250", "2024-03-07T09:05:01" → parts (null when it is not such a value) */
function dateParts(v) {
  const m = String(v).match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?)?/);
  if (!m) return null;
  return { y: m[1], mo: m[2], d: m[3], h: m[4] ?? "00", mi: m[5] ?? "00", s: m[6] ?? "00", f: (m[7] ?? "").padEnd(3, "0").slice(0, 3) };
}

/** a date / timestamp written with the pattern: yyyy yy mm m dd d hh h nn ss fff (mm = month, nn = minutes) */
export function formatDateText(v, pattern) {
  const p = dateParts(v);
  if (!p || !pattern) return v === null || v === undefined ? "" : String(v);
  return pattern.replace(/yyyy|yy|mm|m|dd|d|hh|h|nn|ss|fff/g, (t) => {
    switch (t) {
      case "yyyy": return p.y;
      case "yy": return p.y.slice(2);
      case "mm": return p.mo;
      case "m": return String(+p.mo);
      case "dd": return p.d;
      case "d": return String(+p.d);
      case "hh": return p.h;
      case "h": return String(+p.h);
      case "nn": return p.mi;
      case "ss": return p.s;
      default: return p.f;
    }
  });
}

/** text of a grid cell by the kind of its column */
export function formatCell(v, kind, scale, ds = DEFAULT_DISPLAY) {
  if (v === null || v === undefined) return "";
  if (kind === "number" && typeof v === "number") return formatNumber(v, scale, ds);
  if (kind === "date" && typeof v === "string") return formatDateText(v, ds.dateFmt);
  if (kind === "datetime" && typeof v === "string") return formatDateText(v, ds.tsFmt);
  return typeof v === "boolean" ? (v ? "true" : "false") : String(v);
}
