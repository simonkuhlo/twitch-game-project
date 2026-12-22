// Calling the JSON APIs of our web servers.

// An HTTP error. `detail` is the body's `detail` as the server sent it (usually a text; some
// routes send a list of problems), `errors` the body's field errors (`[{ path, message }]`,
// the manager's settings use them), `body` the whole parsed body.
export class ApiError extends Error {
  constructor(status, body) {
    const detail = body?.detail ?? null;
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
    this.errors = Array.isArray(body?.errors) ? body.errors : [];
    this.body = body;
  }
}

// api(method, path, body?): the parsed JSON response, or throws ApiError. The body is sent as
// JSON; a File or Blob is sent as it is.
// Sends the X-Tgame header our servers require on changes (see tg_runtime.webserver).
export async function api(method, path, body) {
  const init = { method, headers: { "X-Tgame": "1" } };
  if (body instanceof Blob) {
    init.headers["Content-Type"] = "application/octet-stream";
    init.body = body;
  } else if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}
