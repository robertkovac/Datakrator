import assert from "node:assert/strict";
import { formatNumber, formatDateText, formatCell, DEFAULT_DISPLAY } from "../../datakrator/web/static/js/numfmt.js";
let n = 0;
const t = (name, fn) => { fn(); n++; console.log("OK", name); };
const SI = { ...DEFAULT_DISPLAY, intGroup: true, decGroup: true, intThousandSep: ".", decThousandSep: ".", decimalSep: ",", decimals: "scale", dateFmt: "dd.mm.yyyy", tsFmt: "dd.mm.yyyy hh:nn:ss" };

t("default display = as before", () => {
  assert.equal(formatNumber(1234567, 0), "1234567");
  assert.equal(formatNumber(1234.5, -1), "1234.5");
  assert.equal(formatNumber(0.1 + 0.2, -1), "0.3");
  assert.equal(formatDateText("2024-03-07", DEFAULT_DISPLAY.dateFmt), "2024-03-07");
  assert.equal(formatDateText("2024-03-07 09:05:01", DEFAULT_DISPLAY.tsFmt), "2024-03-07 09:05:01");
});
t("whole numbers: thousands separator on / off", () => {
  assert.equal(formatNumber(1234567, 0, SI), "1.234.567");
  assert.equal(formatNumber(-1234, 0, SI), "-1.234");
  assert.equal(formatNumber(999, 0, SI), "999");
  assert.equal(formatNumber(1234567, 0, { ...SI, intGroup: false }), "1234567");
});
t("decimal numbers: separators and the scale of the column", () => {
  assert.equal(formatNumber(1234567.5, 2, SI), "1.234.567,50");
  assert.equal(formatNumber(5, 2, SI), "5,00");                 // 5.00 arrives as 5
  assert.equal(formatNumber(-0.001, 2, SI), "0,00");
  assert.equal(formatNumber(1234.5678, -1, SI), "1.234,5678");  // unknown scale: as needed
  assert.equal(formatNumber(1234.5, 2, { ...SI, decThousandSep: " ", decimalSep: "." }), "1 234.50");
  assert.equal(formatNumber(1234.5, 2, { ...SI, decThousandSep: "'" }), "1'234,50");
  assert.equal(formatNumber(1234.5, 2, { ...SI, decGroup: false }), "1234,50");
});
t("fixed number of decimals", () => {
  assert.equal(formatNumber(2.5, -1, { ...SI, decimals: 3 }), "2,500");
  assert.equal(formatNumber(2.567, 4, { ...SI, decimals: 1 }), "2,6");
  assert.equal(formatNumber(1234.5, 2, { ...SI, decimals: 0 }), "1.235");
  assert.equal(formatNumber(7, 0, { ...SI, decimals: 2 }), "7");    // whole-number column stays whole
});
t("whole and decimal numbers have their own separators", () => {
  const ds = { ...SI, intThousandSep: " ", decThousandSep: ".", decimalSep: "," };
  assert.equal(formatNumber(1234567, 0, ds), "1 234 567");
  assert.equal(formatNumber(1234567.5, 2, ds), "1.234.567,50");
  assert.equal(formatNumber(1234567, 0, { ...DEFAULT_DISPLAY, intGroup: true }), "1.234.567");     // no clash with "." decimals
});
t("settings of 1.23.0 (one thousands separator)", () => {
  assert.equal(formatNumber(1234567, 0, { intGroup: true, thousandSep: "'" }), "1'234'567");
});
t("big numbers as text are left alone", () => assert.equal(formatNumber("12345678901234567890", 0, SI), "12345678901234567890"));
t("dates and timestamps", () => {
  assert.equal(formatDateText("2024-03-07", "dd.mm.yyyy"), "07.03.2024");
  assert.equal(formatDateText("2024-03-07", "d.m.yy"), "7.3.24");
  assert.equal(formatDateText("2024-03-07 09:05:01.25", "dd.mm.yyyy hh:nn:ss.fff"), "07.03.2024 09:05:01.250");
  assert.equal(formatDateText("2024-03-07T19:05:00", "mm/dd/yyyy h:nn"), "03/07/2024 19:05");
  assert.equal(formatDateText("not a date", "dd.mm.yyyy"), "not a date");
});
t("cells by kind", () => {
  assert.equal(formatCell(1500, "number", 0, SI), "1.500");
  assert.equal(formatCell("2024-12-31", "date", null, SI), "31.12.2024");
  assert.equal(formatCell("2024-12-31 23:59:00", "datetime", null, SI), "31.12.2024 23:59:00");
  assert.equal(formatCell("abc", "text", null, SI), "abc");
  assert.equal(formatCell(null, "number", 0, SI), "");
});
console.log(`\n${n} tests passed`);
