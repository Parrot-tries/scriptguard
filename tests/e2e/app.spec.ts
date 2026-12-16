import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const FIXTURES = path.join(__dirname, "..", "..", "fixtures");

type Upload = {
  primary: string;
  renderedPdf?: string;
  referenceDocument?: string;
  referenceImage?: string;
};

async function choose(page: Page, label: string, relativePath: string): Promise<void> {
  await page
    .locator("label", { hasText: label })
    .locator('input[type="file"]')
    .setInputFiles(path.join(FIXTURES, relativePath));
}

async function startAnalysis(page: Page, upload: Upload): Promise<string> {
  await page.goto("/upload");
  await choose(page, "Primary document", upload.primary);
  if (upload.renderedPdf) await choose(page, "Exported PDF", upload.renderedPdf);
  if (upload.referenceDocument) await choose(page, "Reference source", upload.referenceDocument);
  if (upload.referenceImage) await choose(page, "Reference page image", upload.referenceImage);
  await page.getByRole("button", { name: "Start inspection" }).click();
  await page.waitForURL(/\/analyses\/an_/, { timeout: 30_000 });
  const id = page.url().split("/").pop();
  expect(id).toBeTruthy();
  return id as string;
}

test("landing page, navigation, and live health endpoint", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Every character matters.");
  await expect(page.getByRole("link", { name: "Run an inspection" })).toBeVisible();
  await expect(page.getByRole("link", { name: "How it works" })).toBeVisible();

  const health = await page.request.get("/api/health");
  expect(health.ok()).toBeTruthy();
  const body = (await health.json()) as { status: string; worker_started: boolean; database: string };
  expect(body.status).toBe("ok");
  expect(body.database).toBe("ok");
  expect(body.worker_started).toBe(true);

  await page.getByRole("link", { name: "Docs", exact: true }).click();
  await expect(page).toHaveURL(/\/docs$/);
});

test("documentation page and interactive API docs", async ({ page }) => {
  await page.goto("/docs");
  await expect(page.getByRole("heading", { name: "How SCRIPTGUARD reaches a verdict" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Checks and precedence" })).toBeVisible();
  await expect(page.getByText("NOT TESTED", { exact: false }).first()).toBeVisible();

  const swagger = await page.request.get("/api/docs");
  expect(swagger.status()).toBe(200);
  expect((await swagger.text()).toLowerCase()).toContain("swagger");
});

test("upload form rejects missing and incomplete pairs", async ({ page }) => {
  await page.goto("/upload");
  await page.getByRole("button", { name: "Start inspection" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Choose a primary document first." })).toBeVisible();

  await choose(page, "Primary document", "text/nepali_clean.txt");
  await page.getByRole("button", { name: "Start inspection" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "needs its exported PDF" })).toBeVisible();
});

test("clean TXT/PDF pair passes and every report tab renders", async ({ page }) => {
  const id = await startAnalysis(page, {
    primary: "text/nepali_clean.txt",
    renderedPdf: "pdf/clean_noto.pdf",
  });

  await expect(page.getByText("All required checks ran").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("PASS", { exact: true }).first()).toBeVisible();

  const jsonHref = await page.getByRole("link", { name: "JSON report" }).getAttribute("href");
  expect(jsonHref).toContain(`/api/analyses/${id}/report?format=json`);
  expect(jsonHref).toContain("download=true");

  const jsonResponse = await page.request.get(jsonHref as string);
  expect(jsonResponse.status()).toBe(200);
  expect(jsonResponse.headers()["content-disposition"]).toContain("attachment");
  const report = (await jsonResponse.json()) as {
    status: string;
    complete: boolean;
    checks: unknown[];
    extraction: { needs_ocr: boolean };
    primary: { filename: string };
  };
  expect(report.status).toBe("PASS");
  expect(report.complete).toBe(true);
  expect(report.checks).toHaveLength(9);
  expect(report.extraction.needs_ocr).toBe(false);
  expect(report.primary.filename).toBe("nepali_clean.txt");

  const htmlHref = await page.getByRole("link", { name: "HTML" }).getAttribute("href");
  const htmlResponse = await page.request.get(htmlHref as string);
  expect(htmlResponse.status()).toBe(200);
  expect((await htmlResponse.text()).toLowerCase()).toContain("<!doctype html");

  const summaryHref = await page.getByRole("link", { name: "Summary" }).getAttribute("href");
  const summaryResponse = await page.request.get(summaryHref as string);
  expect(summaryResponse.status()).toBe(200);
  const summary = await summaryResponse.text();
  expect(summary).toContain("SCRIPTGUARD");
  expect(summary).toContain("PASS");

  await expect(page.getByText("Check results")).toBeVisible();
  await page.getByRole("tab", { name: "Text & diff" }).click();
  await expect(page.getByRole("heading", { name: "Comparison" })).toBeVisible();
  await expect(page.getByText("Primary text", { exact: true })).toBeVisible();
  await expect(page.getByText("PDF text layer", { exact: true })).toBeVisible();

  await page.getByRole("tab", { name: "Unicode" }).click();
  await expect(page.getByText("Devanagari inventory")).toBeVisible();
  await expect(page.getByText(/Primary script:/)).toBeVisible();

  await page.getByRole("tab", { name: "Shaping" }).click();
  await expect(page.getByText("Cluster table")).toBeVisible();

  await page.getByRole("tab", { name: "PDF & fonts" }).click();
  await expect(page.getByText("Embedded fonts")).toBeVisible();
  await expect(page.getByText("Noto Sans Devanagari").first()).toBeVisible();

  await page.getByRole("tab", { name: "Rendering" }).click();
  await expect(page.getByText("Rendered page previews")).toBeVisible();
  const preview = page.getByAltText(/Rendered preview of page/).first();
  await expect(preview).toBeVisible();
  await expect
    .poll(() => preview.evaluate((element) => (element as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0);
});

test("altered PDF fails with a traceable comparison finding", async ({ page }) => {
  await startAnalysis(page, {
    primary: "text/nepali_clean.txt",
    renderedPdf: "pdf/nepali_altered.pdf",
  });

  await expect(page.getByText("All required checks ran").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("FAIL", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("extracted-text-mismatch")).toBeVisible();

  await page.getByRole("tab", { name: "Text & diff" }).click();
  const deleted = page.getByText("Deleted", { exact: true }).locator("..");
  await expect(deleted).toContainText("1");
  await expect(page.locator("span.chip", { hasText: "delete" }).first()).toBeVisible();
});

test("OCR-only PDF is reported as not tested, never guessed", async ({ page }) => {
  await startAnalysis(page, { primary: "pdf/nepali_ocr_scan.pdf" });

  await expect(page.getByText("Incomplete: a required check did not run").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("OCR required", { exact: true })).toBeVisible();
  await expect(page.getByText("NOT TESTED", { exact: true }).first()).toBeVisible();

  await page.getByRole("tab", { name: "Rendering" }).click();
  await expect(page.getByText("Rendered page previews")).toBeVisible();
});

test("PDF primary with a reference source passes", async ({ page }) => {
  await startAnalysis(page, {
    primary: "pdf/clean_noto.pdf",
    referenceDocument: "text/nepali_clean.txt",
  });

  await expect(page.getByText("All required checks ran").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("PASS", { exact: true }).first()).toBeVisible();

  await page.getByRole("tab", { name: "Text & diff" }).click();
  await expect(page.getByText("Source text", { exact: true })).toBeVisible();
  await expect(page.getByText("PDF text layer", { exact: true })).toBeVisible();
});

test("reference image difference raises a warning and shows the overlay", async ({ page }) => {
  await startAnalysis(page, {
    primary: "text/nepali_clean.txt",
    renderedPdf: "pdf/clean_noto.pdf",
    referenceImage: "reference/clean_page_001_changed.png",
  });

  await expect(page.getByText("All required checks ran").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("WARNING", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("visual-difference")).toBeVisible();

  await page.getByRole("tab", { name: "Rendering" }).click();
  await expect(page.getByText("Difference overlay")).toBeVisible();
  const diff = page.getByAltText("Difference overlay between the rendered page and the reference image");
  await expect(diff).toBeVisible();
  await expect
    .poll(() => diff.evaluate((element) => (element as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0);
});

test("history lists completed inspections and links to the report", async ({ page }) => {
  await page.goto("/analyses");
  await expect(page.getByRole("heading", { name: "Inspection record" })).toBeVisible();
  await expect(page.locator("table tbody tr").first()).toBeVisible();

  await page.getByRole("button", { name: "Completed", exact: true }).click();
  const row = page.locator("table tbody tr").first();
  await expect(row).toBeVisible();
  await expect(row.getByRole("link", { name: "Report →" })).toBeVisible();
  await row.getByRole("link", { name: "Report →" }).click();
  await expect(page).toHaveURL(/\/analyses\/an_/);
});

test("settings persist, reject out-of-range values, and revert", async ({ page }) => {
  await page.goto("/settings");
  const dpi = page.getByLabel("Render DPI");
  await expect(dpi).toHaveValue("96");

  await dpi.fill("72");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status")).toContainText("Settings saved");

  await page.reload();
  await expect(page.getByLabel("Render DPI")).toHaveValue("72");

  await page.getByLabel("Render DPI").fill("999");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "between 48 and 200" })).toBeVisible();

  await page.getByRole("button", { name: "Revert changes" }).click();
  await expect(page.getByLabel("Render DPI")).toHaveValue("72");

  await page.getByLabel("Render DPI").fill("96");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status")).toContainText("Settings saved");
});

test("delete removes the record and its artifacts", async ({ page }) => {
  const id = await startAnalysis(page, {
    primary: "text/nepali_clean.txt",
    renderedPdf: "pdf/clean_noto.pdf",
  });
  await expect(page.getByText("All required checks ran").first()).toBeVisible({ timeout: 45_000 });

  page.once("dialog", (dialog) => {
    void dialog.accept();
  });
  await page.getByRole("button", { name: "Delete" }).click();
  await page.waitForURL(/\/analyses$/, { timeout: 15_000 });

  const gone = await page.request.get(`/api/analyses/${id}`);
  expect(gone.status()).toBe(404);
});

test("unknown analysis and unknown route show honest error states", async ({ page }) => {
  await page.goto("/analyses/an_missing");
  await expect(page.getByText("Analysis not found")).toBeVisible();

  await page.goto("/missing-route");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});
