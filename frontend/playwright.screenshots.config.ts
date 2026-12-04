import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

/** Screenshot capture only. Reuses the throwaway simulation stack from the main config. */
export default defineConfig({
  ...base,
  testMatch: "**/*.capture.ts",
  timeout: 300_000,
  reporter: [["list"]],
  use: { ...base.use, screenshot: "off", trace: "off" },
});
