import http from "node:http";
import net from "node:net";

// Local demo only (started by `e2e/demo.sh`, never by the tests): a reverse proxy in front of the
// web server that gives every request the seeded admin's session cookie, so the browser never
// shows the sign-in page. The web app itself is unchanged: it still checks the session with the
// worker, and the token is the scripted fixture worker's synthetic one (e2e/fixture-identity.ts),
// which no real worker accepts. `/login` redirects to the console. It listens on 127.0.0.1 only. `DEMO_AUTOLOGIN=0` makes it a plain
// pass-through, so the sign-in flow can be tried by hand.

const LISTEN_PORT = Number(process.env.PROXY_LISTEN_PORT);
const UPSTREAM_PORT = Number(process.env.PROXY_UPSTREAM_PORT);
const DEV_ADMIN_TOKEN = "aw_sess_TEST_DEV_ADMIN";
const SESSION_COOKIE = "aw_session";
const AUTOLOGIN = process.env.DEMO_AUTOLOGIN !== "0";

if (!Number.isInteger(LISTEN_PORT) || !Number.isInteger(UPSTREAM_PORT))
  throw new Error("Set PROXY_LISTEN_PORT and PROXY_UPSTREAM_PORT.");

/** The request's cookies with any session cookie replaced by the seeded admin's. */
function withAdminSession(cookie: string | undefined): string {
  const others = (cookie ?? "")
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part !== "" && !part.startsWith(`${SESSION_COOKIE}=`));
  return [...others, `${SESSION_COOKIE}=${DEV_ADMIN_TOKEN}`].join("; ");
}

/** The sign-in page has nothing to do when everyone is signed in; go to the console instead. */
const isSignInPage = (request: http.IncomingMessage) =>
  request.method === "GET" && /^\/login(?:[/?]|$)/.test(request.url ?? "");

const server = http.createServer((request, response) => {
  if (AUTOLOGIN && isSignInPage(request)) {
    response.writeHead(302, { location: "/admin/overview" });
    response.end();
    return;
  }
  const headers = { ...request.headers };
  if (AUTOLOGIN) headers.cookie = withAdminSession(headers.cookie);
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

server.listen(LISTEN_PORT, "127.0.0.1");
