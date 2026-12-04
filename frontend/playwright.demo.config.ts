import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

/** Demo video only. Reuses the throwaway simulation stack from the main config. */
export default defineConfig({
  ...base,
  testMatch: "**/*.demo.ts",
  timeout: 420_000,
  reporter: [["list"]],
  use: { ...base.use, screenshot: "off", trace: "off", video: "off" },
});
