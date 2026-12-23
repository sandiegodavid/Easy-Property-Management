/**
 * Cloudflare Create-Only Evidence Worker (STORAGE-001.1 / Decision 2.2).
 *
 * Independently enforces create-only writes on `epm-evidence` using the native
 * Workers R2 binding (`onlyIf: { etagDoesNotMatch: "*" }`) with zero R2 S3
 * credentials in Cloudflare Secrets.
 *
 * Security invariants:
 * - Accepts PUT ONLY (rejects GET/HEAD/POST/DELETE/LIST with 405).
 * - Authenticates short-lived per-operator Ed25519 bearer tokens minted by
 *   host-side `epm-r2-cred-issuer.service` against `env.WORKER_TOKEN_PUBLIC_KEY_B64`.
 * - Enforces exact canonical key format and `key.deployment_id === token.deployment_id`
 *   and `key.operator_id === token.operator_id` (403 on mismatch).
 * - Maps native R2 binding `obj !== null` -> 201 Created, `obj === null` -> 412
 *   Precondition Failed (`{"code":"blob_already_exists"}`), and thrown exceptions -> 503.
 */

export const MAX_BODY_BYTES = 104_857_600; // 100 MiB Workers single-request ceiling
const CLOCK_SKEW_SECONDS = 30;
const WORKER_SCOPE = "evidence_create_only";
const CANONICAL_KEY_RE =
  /^deployments\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/operators\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/blobs\/([0-9a-f]{64})$/;

function jsonResponse(status, body, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...extraHeaders,
    },
  });
}

function decodeBase64(b64) {
  const binary = atob(b64);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    out[i] = binary.charCodeAt(i);
  }
  return out;
}

function decodeBase64Url(b64url) {
  const padded =
    b64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64url.length % 4)) % 4);
  return decodeBase64(padded);
}

async function verifyBearerToken(authHeader, publicKeyB64, nowSeconds) {
  if (!authHeader || !authHeader.startsWith("Bearer ")) {
    return { error: jsonResponse(401, { code: "missing_bearer_token" }) };
  }
  if (!publicKeyB64 || typeof publicKeyB64 !== "string") {
    return { error: jsonResponse(503, { code: "worker_public_key_not_configured" }) };
  }
  const token = authHeader.slice("Bearer ".length).trim();
  const parts = token.split(".");
  if (parts.length !== 2 || !parts[0] || !parts[1]) {
    return { error: jsonResponse(401, { code: "malformed_bearer_token" }) };
  }
  const [payloadB64, sigB64] = parts;
  let pubKey;
  let signatureBytes;
  let payloadBytes;
  try {
    const rawPub = decodeBase64(publicKeyB64.trim());
    pubKey = await crypto.subtle.importKey("raw", rawPub, { name: "Ed25519" }, false, ["verify"]);
    signatureBytes = decodeBase64Url(sigB64);
    payloadBytes = decodeBase64Url(payloadB64);
  } catch {
    return { error: jsonResponse(401, { code: "invalid_bearer_token" }) };
  }
  const valid = await crypto.subtle.verify(
    "Ed25519",
    pubKey,
    signatureBytes,
    new TextEncoder().encode(payloadB64),
  );
  if (!valid) {
    return { error: jsonResponse(401, { code: "invalid_token_signature" }) };
  }
  let claims;
  try {
    claims = JSON.parse(new TextDecoder().decode(payloadBytes));
  } catch {
    return { error: jsonResponse(401, { code: "malformed_token_claims" }) };
  }
  if (
    !claims ||
    typeof claims !== "object" ||
    claims.scope !== WORKER_SCOPE ||
    typeof claims.deployment_id !== "string" ||
    typeof claims.operator_id !== "string" ||
    typeof claims.exp !== "number" ||
    typeof claims.iat !== "number"
  ) {
    return { error: jsonResponse(403, { code: "invalid_token_scope" }) };
  }
  if (nowSeconds >= claims.exp || claims.iat > nowSeconds + CLOCK_SKEW_SECONDS) {
    return { error: jsonResponse(401, { code: "token_expired" }) };
  }
  return { claims };
}

function parseContentLength(headerValue) {
  if (headerValue === null || !/^\d+$/.test(headerValue.trim())) {
    return { error: jsonResponse(411, { code: "content_length_required" }) };
  }
  const parsed = Number(headerValue.trim());
  if (!Number.isSafeInteger(parsed) || parsed < 0) {
    return { error: jsonResponse(400, { code: "invalid_content_length" }) };
  }
  if (parsed > MAX_BODY_BYTES) {
    return { error: jsonResponse(413, { code: "payload_too_large", max_bytes: MAX_BODY_BYTES }) };
  }
  return { contentLength: parsed };
}

export default {
  async fetch(request, env) {
    if (request.method !== "PUT") {
      return jsonResponse(405, { code: "method_not_allowed" }, { Allow: "PUT" });
    }
    const nowSeconds = Math.floor(Date.now() / 1000);
    const auth = await verifyBearerToken(
      request.headers.get("Authorization"),
      env?.WORKER_TOKEN_PUBLIC_KEY_B64,
      nowSeconds,
    );
    if (auth.error) {
      return auth.error;
    }

    const url = new URL(request.url);
    const key = url.pathname.replace(/^\/+/, "");
    const match = CANONICAL_KEY_RE.exec(key);
    if (!match) {
      return jsonResponse(400, { code: "invalid_evidence_key" });
    }
    const [, keyDeploymentId, keyOperatorId] = match;
    if (
      keyDeploymentId !== auth.claims.deployment_id ||
      keyOperatorId !== auth.claims.operator_id
    ) {
      return jsonResponse(403, { code: "operator_prefix_mismatch" });
    }

    const lengthCheck = parseContentLength(request.headers.get("Content-Length"));
    if (lengthCheck.error) {
      return lengthCheck.error;
    }
    const { contentLength } = lengthCheck;

    let bodyToPut;
    if (contentLength === 0) {
      bodyToPut = new Uint8Array(0);
    } else if (!request.body) {
      return jsonResponse(400, { code: "missing_request_body" });
    } else if (typeof FixedLengthStream === "function") {
      const fixed = new FixedLengthStream(contentLength);
      request.body.pipeTo(fixed.writable).catch(() => {});
      bodyToPut = fixed.readable;
    } else {
      bodyToPut = request.body;
    }

    try {
      const obj = await env.EVIDENCE_BUCKET.put(key, bodyToPut, {
        onlyIf: { etagDoesNotMatch: "*" },
      });
      if (obj === null) {
        return jsonResponse(412, { code: "blob_already_exists" });
      }
      return jsonResponse(201, {
        ok: true,
        key,
        etag: obj.etag,
        size: obj.size,
      });
    } catch {
      return jsonResponse(503, { code: "evidence_storage_unavailable" });
    }
  },
};
