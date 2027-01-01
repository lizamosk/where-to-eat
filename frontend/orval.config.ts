import { defineConfig } from "orval";

export default defineConfig({
  api: { input: "openapi.json", output: { schemas: { path: "lib/api-types.ts", mode: "single" } } },
});
