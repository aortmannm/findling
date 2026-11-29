// Everything renders in the browser; the build is a set of static files.
export const prerender = true;
export const ssr = false;

// Pages build to <route>/index.html, which any static file server finds.
export const trailingSlash = "always";
