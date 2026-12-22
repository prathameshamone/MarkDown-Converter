// Prints samples/files/report.html to samples/files/report.pdf with a local Chrome.
// Usage: node samples/make_pdf.mjs <path-to-chrome>   (needs puppeteer-core: npm i -g puppeteer-core or run where it is installed)
import puppeteer from "puppeteer-core";
import { pathToFileURL } from "node:url";
import path from "node:path";

const chrome = process.argv[2] || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const dir = path.join(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, "$1")), "files");
const browser = await puppeteer.launch({ executablePath: chrome, headless: true });
const page = await browser.newPage();
await page.goto(pathToFileURL(path.join(dir, "report.html")).href);
await page.pdf({ path: path.join(dir, "report.pdf"), format: "A4" });
await browser.close();
console.log("wrote", path.join(dir, "report.pdf"));
