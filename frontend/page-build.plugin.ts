import { createHash } from "node:crypto";
import type { Plugin } from "vite";

/**
 * Names the build in <meta name="chavanni-build">, so that an open tab can tell that the server has
 * newer page files. File names carry a hash of their contents, so the name changes with any file.
 * The dev server has no such tag. Put this after every plugin that changes the page.
 */
export function pageBuild(): Plugin {
  return {
    name: "chavanni-page-build",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(html, ctx) {
        const files = Object.keys(ctx.bundle ?? {}).sort();
        const content = createHash("sha256").update([html, ...files].join("\n")).digest("hex").slice(0, 16);
        return [{ tag: "meta", attrs: { name: "chavanni-build", content }, injectTo: "head" }];
      },
    },
  };
}
