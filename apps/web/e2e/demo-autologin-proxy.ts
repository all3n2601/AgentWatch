import http from "node:http";
import net from "node:net";

// Local demo only (started by `e2e/demo.sh`, never by the tests): reverse proxies in front of the
// web server that give every request one seeded account's session cookie, so the browser never
// shows the sign-in page: the platform admin on one port, an enterprise member on the other. The
// web app itself is unchanged: it still checks the session with the worker, and each token is the
// scripted fixture worker's synthetic one (e2e/fixture-identity.ts), which no real worker accepts.
// `/login` redirects to that account's home. Both listen on 127.0.0.1 only. `DEMO_AUTOLOGIN=0`
// makes them plain pass-throughs, so the sign-in flow can be tried by hand.

const UPSTREAM_PORT = Number(process.env.PROXY_UPSTREAM_PORT);
const SESSION_COOKIE = "aw_session";
const AUTOLOGIN = process.env.DEMO_AUTOLOGIN !== "0";

type Account = { port: number; token: string; home: string };
const accounts: Account[] = [
  {
    port: Number(process.env.PROXY_LISTEN_PORT),
    token: "aw_sess_TEST_DEV_ADMIN",
    home: "/admin/overview",
  },
  {
    port: Number(process.env.PROXY_MEMBER_LISTEN_PORT),
    token: "aw_sess_TEST_DEV_MEMBER",
    home: "/",
  },
];

if (
  !Number.isInteger(UPSTREAM_PORT) ||
  accounts.some((a) => !Number.isInteger(a.port))
)
  throw new Error(
    "Set PROXY_LISTEN_PORT, PROXY_MEMBER_LISTEN_PORT and PROXY_UPSTREAM_PORT.",
  );

/** The request's cookies with any session cookie replaced by the account's. */
function withSession(cookie: string | undefined, token: string): string {
  const others = (cookie ?? "")
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part !== "" && !part.startsWith(`${SESSION_COOKIE}=`));
  return [...others, `${SESSION_COOKIE}=${token}`].join("; ");
}

/** The sign-in page has nothing to do when everyone is signed in; go to the home instead. */
const isSignInPage = (request: http.IncomingMessage) =>
  request.method === "GET" && /^\/login(?:[/?]|$)/.test(request.url ?? "");

function serve({ port, token, home }: Account) {
  const server = http.createServer((request, response) => {
    if (AUTOLOGIN && isSignInPage(request)) {
      response.writeHead(302, { location: home });
      response.end();
      return;
    }
    const headers = { ...request.headers };
    if (AUTOLOGIN) headers.cookie = withSession(headers.cookie, token);
    const upstream = http.request(
      {
        host: "127.0.0.1",
        port: UPSTREAM_PORT,
        method: request.method,
        path: request.url,
        headers,
      },
      (answer) => {
        response.writeHead(answer.statusCode ?? 502, answer.headers);
        answer.pipe(response);
      },
    );
    upstream.on("error", () => {
      if (!response.headersSent) response.writeHead(502);
      response.end("The web server did not answer.");
    });
    request.pipe(upstream);
  });
  // `next dev` keeps a WebSocket open for hot reload and does not finish loading a page's code
  // without it, so upgrade requests are tunnelled to the web server as they are.
  server.on("upgrade", (request, socket, head) => {
    const upstream = net.connect(UPSTREAM_PORT, "127.0.0.1", () => {
      const requestLine = `${request.method} ${request.url} HTTP/${request.httpVersion}`;
      const headerLines: string[] = [];
      for (let i = 0; i < request.rawHeaders.length; i += 2)
        headerLines.push(
          `${request.rawHeaders[i]}: ${request.rawHeaders[i + 1]}`,
        );
      upstream.write(`${[requestLine, ...headerLines].join("\r\n")}\r\n\r\n`);
      if (head.length > 0) upstream.write(head);
      socket.pipe(upstream).pipe(socket);
    });
    upstream.on("error", () => socket.destroy());
    socket.on("error", () => upstream.destroy());
  });
  server.listen(port, "127.0.0.1");
}

for (const account of accounts) serve(account);
