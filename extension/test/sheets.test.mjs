// Spreadsheets: display values, formulas without saved results, emoji entities.
// Mirrors backend/tests/test_sheets.py (same raw workbooks, same expected text).
import { test } from "node:test";
import assert from "node:assert/strict";
import JSZip from "jszip";
import { quoteSymbols, sheetToMarkdown, withAstralEntities } from "../src/lib/office.js";
import { hidesDigits, stored } from "../src/lib/numfmt.js";
import { cleanMarkdown } from "../src/lib/cleanup.js";

const CT = `<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>`;
const RELS = `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`;
const WB = `<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>`;
const WB_RELS = `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`;
const STYLE_PARTS = `<fonts count="1"><font><sz val="11"/></font></fonts><fills count="1"><fill><patternFill patternType="none"/></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>`;
const styles = (numFmts, xfs) =>
  `<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">` +
  `<numFmts>${numFmts}</numFmts>${STYLE_PARTS}<cellXfs>${xfs}</cellXfs></styleSheet>`;
const sheet = (rows) =>
  `<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${rows}</sheetData></worksheet>`;

const RAW_ROWS = `
<row r="1"><c r="A1" t="inlineStr"><is><t>Item</t></is></c><c r="B1" t="inlineStr"><is><t>Value</t></is></c></row>
<row r="2"><c r="A2" t="inlineStr"><is><t>Status: &#128640; Done | &#x1F4CA; Data | &#9989; ok</t></is></c><c r="B2" s="1"><v>125450.75</v></c></row>
<row r="3"><c r="A3" t="inlineStr"><is><t>Sum</t></is></c><c r="B3"><f>B2+1</f><v></v></c></row>
<row r="4"><c r="A4" t="inlineStr"><is><t>Saved</t></is></c><c r="B4"><f>2+5</f><v>7</v></c></row>
<row r="5"><c r="A5" t="inlineStr"><is><t>Empty text</t></is></c><c r="B5" t="str"><f>IF(1,"","x")</f><v></v></c></row>
<row r="6"><c r="A6" t="inlineStr"><is><t>Duration</t></is></c><c r="B6" s="2"><v>1.5104166666666667</v></c></row>`;
const RAW_STYLES = styles(
  `<numFmt numFmtId="164" formatCode="&#8377;#,##0.00"/><numFmt numFmtId="165" formatCode="[h]:mm:ss"/>`,
  `<xf numFmtId="0"/><xf numFmtId="164" applyNumberFormat="1"/><xf numFmtId="165" applyNumberFormat="1"/>`,
);

async function xlsx(stylesXml, sheetXml) {
  const zip = new JSZip();
  zip.file("[Content_Types].xml", CT);
  zip.file("_rels/.rels", RELS);
  zip.file("xl/workbook.xml", WB);
  zip.file("xl/_rels/workbook.xml.rels", WB_RELS);
  zip.file("xl/styles.xml", stylesXml);
  zip.file("xl/worksheets/sheet1.xml", sheetXml);
  const u8 = await zip.generateAsync({ type: "uint8array" });
  return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
}
const convert = async (buf) => cleanMarkdown((await sheetToMarkdown(buf, "xlsx")).markdown).trim();

test("raw workbook: emojis from entities, ₹ format, formulas without results, saved results", async () => {
  assert.equal(
    await convert(await xlsx(RAW_STYLES, sheet(RAW_ROWS))),
    "|Item|Value|\n|---|---|\n" +
      "|Status: 🚀 Done \\| 📊 Data \\| ✅ ok|₹125,450.75|\n" +
      "|Sum|=B2+1|\n" +
      "|Saved|7|\n" +
      "|Empty text||\n" +
      "|Duration|36:15:00|",
  );
});

// one row per format of the suite's Data_Types_Formatting sheet (same rows as the backend test)
const FORMAT_ROWS = [
  [125450.75, 164, "&#8377;#,##0.00", "₹125,450.75"],
  [-4500.5, 165, "$#,##0.00;($#,##0.00)", "($4,500.50)"],
  [0.8754, 10, null, "87.54%"],
  [4.52e-7, 11, null, "4.52E-07"],
  [98765432101234, 1, null, "98765432101234"],
  [46096, 166, "mm/dd/yyyy", "03/15/2026"],
  [46309, 167, "dddd, mmmm dd, yyyy", "Wednesday, October 14, 2026"],
  [0.8649305555555555, 168, "hh:mm:ss AM/PM", "08:45:30 PM"],
  [0, 3, null, "0"],
  [0.375, 12, null, "3/8"],
  [3.14159265358979, 169, "0.0000000000", "3.1415926536 (3.14159265358979)"], // digits hidden: stored value too
  [1.5104166666666667, 170, "[h]:mm:ss", "36:15:00"],
  [0.125, 9, null, "13% (0.125)"],
  [0.30000000000000004, 171, "0.0", "0.3"], // floating-point noise is not a hidden digit
  [1234.5, 172, "$#,##0.00", "$1,234.50"],
  [1234.567, 173, "$#,##0.00", "$1,234.57 (1234.567)"],
  [2.7, 174, "# ?/4", "2 3/4 (2.7)"],
  [0.5, 12, null, "1/2"],
  [-5, 175, "0;0", "5 (-5)"], // the negative section drops the sign
  [1234567, 176, '#,##0,"K"', "1,235K (1234567)"],
  [-0.004, 2, null, "-0.00 (-0.004)"],
];

test("the suite's formats show what Excel shows", async () => {
  const custom = FORMAT_ROWS.filter((r) => r[2]).map(([, id, code]) => `<numFmt numFmtId="${id}" formatCode="${code.replace(/"/g, "&quot;")}"/>`).join("");
  const xfs = `<xf numFmtId="0"/>` + FORMAT_ROWS.map(([, id]) => `<xf numFmtId="${id}" applyNumberFormat="1"/>`).join("");
  const rows = FORMAT_ROWS.map(([v], k) => `<row r="${k + 1}"><c r="A${k + 1}" s="${k + 1}"><v>${v}</v></c></row>`).join("");
  const out = (await convert(await xlsx(styles(custom, xfs), sheet(rows)))).split("\n");
  assert.deepEqual(out.filter((l) => !l.startsWith("|---")).map((l) => l.replace(/^\||\|$/g, "")), FORMAT_ROWS.map((r) => r[3]));
});

test("unsupported currency symbols are quoted in the format, any symbol", () => {
  assert.equal(quoteSymbols("₹#,##0.00"), '"₹"#,##0.00');
  assert.equal(quoteSymbols("#,##0.00 ₽;-#,##0.00 ₽"), '#,##0.00 "₽";-#,##0.00 "₽"');
  assert.equal(quoteSymbols('"₹"#,##0.00'), '"₹"#,##0.00'); // already quoted
  assert.equal(quoteSymbols("[$₩-412]#,##0"), "[$₩-412]#,##0"); // bracketed currency
  assert.equal(quoteSymbols("\\₹0.00"), "\\₹0.00"); // escaped
});

test("only characters above U+FFFF are decoded, and an untouched workbook keeps its bytes", async () => {
  const buf = await xlsx(RAW_STYLES, sheet(RAW_ROWS));
  const fixed = await withAstralEntities(buf);
  const xml = await (await JSZip.loadAsync(fixed)).file("xl/worksheets/sheet1.xml").async("string");
  assert.ok(xml.includes("🚀") && xml.includes("📊") && xml.includes("&#9989;"));
  const plain = await xlsx(RAW_STYLES, sheet(`<row r="1"><c r="A1" t="inlineStr"><is><t>&#9989; no emoji</t></is></c></row>`));
  assert.equal(await withAstralEntities(plain), plain);
  const notZip = new Uint8Array([0xd0, 0xcf, 0x11, 0xe0]).buffer;
  assert.equal(await withAstralEntities(notZip), notZip);
});

test("numbers in General format are never rounded (same text as the backend)", async () => {
  const rows = [98765432101234, 3.14159265358979, 4.52e-7, 0.1, 7, -12.5, 1e20, 0.00001]
    .map((v, k) => `<row r="${k + 1}"><c r="A${k + 1}"><v>${v}</v></c></row>`).join("");
  const out = (await convert(await xlsx(RAW_STYLES, sheet(rows)))).split("\n").filter((l) => !l.startsWith("|---"));
  assert.deepEqual(out, ["|98765432101234|", "|3.14159265358979|", "|4.52e-07|", "|0.1|", "|7|", "|-12.5|", "|1e+20|", "|1e-05|"]);
});

// same rows as the backend's test: [value, format, hides digits]
const HIDES_ROWS = [
    [3.14159265358979, "0.0000000000", true],
    [3.14159265358979, "0.00000000000000", false],
    [0.30000000000000004, "0.0", false],
    [0.125, "0%", true],
    [0.125, "0.0%", false],
    [1234.5, "$#,##0.00", false],
    [1234.567, "$#,##0.00", true],
    [1234567, '#,##0,"K"', true],
    [1234000, '#,##0,"K"', false],
    [1 / 3, "# ?/?", false],
    [2.7, "# ?/4", true],
    [0.123, "# ???/???", true],
    [123456, "0.00E+00", true],
    [123000, "0.00E+00", false],
    [12345, "##0.0E+0", true],
    [-5, "0;0", true],
    [-5, "0;(0)", false],
    [5, '"Yes"', true],
    [0, '"Yes"', false],
    [45000.5, "yyyy-mm-dd", false],
    [1.5, "[h]:mm", false],
    [2.5, "General", false],
    [2.5, "@", false],
    [7.25, "[<10]0.0;0", true],
    [-7.25, "[<10]0.0;0", false],
];

test("a format hides digits only when the stored value has more", () => {
  for (const [v, fmt, hidden] of HIDES_ROWS) assert.equal(hidesDigits(v, fmt), hidden, `${v} in ${fmt}`);
});

test("the stored value text", () => {
  assert.deepEqual([3.14159265358979, 0.1 + 0.2, 1234567.891, 1e20, 1.5e-5, -0.004, 0, 120].map(stored),
    ["3.14159265358979", "0.3", "1234567.891", "1e+20", "1.5e-05", "-0.004", "0", "120"]);
});
