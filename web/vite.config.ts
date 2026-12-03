import adapter from "@sveltejs/adapter-static";
import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [
    sveltekit({
      // A static build, served by the Findling API. No Node at runtime.
      adapter: adapter(),
    }),
  ],
  server: {
    // `npm run dev` talks to a Findling API running on this machine.
    proxy: { "/api": process.env.FINDLING_API ?? "http://127.0.0.1:8080" },
  },
});
