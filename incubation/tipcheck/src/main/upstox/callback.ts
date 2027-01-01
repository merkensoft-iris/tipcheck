// The loopback end of the sign-in: while one is pending, main listens on the redirect URL's port, on
// 127.0.0.1 only, for the one path Upstox sends the browser back to. Anything else gets a 404; the
// page it answers is plain text in HTML with no script, and no request is ever logged (the query
// carries the authorization code).

import { createServer, type Server } from "node:http";
import { paletteCss } from "../../shared/palette.js";

export interface CallbackPage {
  status: number;
  title: string;
  message: string;
}

export interface CallbackListener {
  close(): Promise<void>;
}

/** Listen for `redirect`'s path; `onHit` gets the query and answers the page the browser shows. */
export function listenForCallback(redirect: URL, onHit: (query: URLSearchParams) => Promise<CallbackPage>): Promise<CallbackListener> {
  const server: Server = createServer((req, res) => {
    const url = new URL(req.url ?? "/", "http://127.0.0.1");
    const answer = (page: CallbackPage) => {
      res.writeHead(page.status, {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        Connection: "close",
      });
      res.end(pageHtml(page));
    };
    if (req.method !== "GET" || url.pathname !== redirect.pathname) {
      answer({ status: 404, title: "Not here", message: "TipCheck answers only its own sign-in link here." });
      return;
    }
    onHit(url.searchParams).then(answer, () =>
      answer({ status: 500, title: "Sign-in failed", message: "TipCheck could not finish the sign-in. Return to TipCheck and try again." }),
    );
  });
  server.keepAliveTimeout = 1000;
  return new Promise((resolve, reject) => {
    server.once("error", (err: NodeJS.ErrnoException) => {
      reject(new Error(err.code === "EADDRINUSE" ? `port ${redirect.port} is already in use on this computer` : `port ${redirect.port} could not be opened (${err.code ?? err.name})`));
    });
    server.listen(Number(redirect.port), "127.0.0.1", () =>
      resolve({
        // Stops listening at once; a page still being answered finishes first (each answer closes
        // its connection), and anything left after two seconds is cut.
        close: () =>
          new Promise<void>((done) => {
            if (!server.listening) return done();
            const cut = setTimeout(() => server.closeAllConnections(), 2000);
            cut.unref();
            server.close(() => {
              clearTimeout(cut);
              done();
            });
            server.closeIdleConnections();
          }),
      }),
    );
  });
}

const escape = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function pageHtml(page: CallbackPage): string {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>TipCheck · ${escape(page.title)}</title>
<style>${paletteCss()}body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:15vh auto;max-width:520px;padding:0 20px;color:var(--ink);background:var(--bg)}
h1{font-size:18px}</style></head>
<body><h1>${escape(page.title)}</h1><p>${escape(page.message)}</p></body></html>`;
}
