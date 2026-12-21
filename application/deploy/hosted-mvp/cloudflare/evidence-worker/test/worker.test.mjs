import assert from "node:assert/strict";
import test from "node:test";
import worker, { MAX_BODY_BYTES } from "../src/index.mjs";

const DEPLOYMENT_ID = "11111111-1111-4111-8111-111111111111";
const OPERATOR_A = "22222222-2222-4222-8222-222222222222";
const OPERATOR_B = "33333333-3333-4333-8333-333333333333";
const SHA256_A = "a".repeat(64);

function b64url(bytes) {
  return Buffer.from(bytes)
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

async function generateKeyPair() {
  const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  const rawPub = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  return {
    privateKey: pair.privateKey,
    publicKeyB64: Buffer.from(rawPub).toString("base64"),
  };
}

async function mintToken(privateKey, overrides = {}) {
  const now = Math.floor(Date.now() / 1000);
  const claims = {
    deployment_id: DEPLOYMENT_ID,
    operator_id: OPERATOR_A,
    scope: "evidence_create_only",
    iat: now - 5,
    exp: now + 900,
    jti: crypto.randomUUID(),
    ...overrides,
  };
  const payloadB64 = b64url(Buffer.from(JSON.stringify(claims), "utf8"));
  const sig = new Uint8Array(
    await crypto.subtle.sign("Ed25519", privateKey, new TextEncoder().encode(payloadB64)),
  );
  return `${payloadB64}.${b64url(sig)}`;
}

function makeFakeBucket() {
  const objects = new Map();
  return {
    objects,
    async put(key, body, options) {
      assert.deepEqual(options, { onlyIf: { etagDoesNotMatch: "*" } });
      if (objects.has(key)) {
        return null; // Native R2 binding resolves null on failed onlyIf!
      }
      let data;
      if (body instanceof Uint8Array) {
        data = body;
      } else {
        const chunks = [];
        for await (const chunk of body) {
          chunks.push(Buffer.from(chunk));
        }
        data = Buffer.concat(chunks);
      }
      objects.set(key, data);
      return { etag: `etag-${key.slice(-8)}`, size: data.byteLength };
    },
  };
}

test("PUT creates new object (201) and maps second PUT null to 412 without overwriting", async () => {
  const { privateKey, publicKeyB64 } = await generateKeyPair();
  const token = await mintToken(privateKey);
  const bucket = makeFakeBucket();
  const env = { EVIDENCE_BUCKET: bucket, WORKER_TOKEN_PUBLIC_KEY_B64: publicKeyB64 };
  const key = `deployments/${DEPLOYMENT_ID}/operators/${OPERATOR_A}/blobs/${SHA256_A}`;
  const url = `https://evidence.example.invalid/${key}`;

  const first = await worker.fetch(
    new Request(url, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Length": "11" },
      body: "ciphertext1",
    }),
    env,
  );
  assert.equal(first.status, 201);
  const firstJson = await first.json();
  assert.equal(firstJson.ok, true);
  assert.equal(firstJson.size, 11);
  assert.ok(firstJson.etag);

  const second = await worker.fetch(
    new Request(url, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Length": "11" },
      body: "overwrite!!",
    }),
    env,
  );
  assert.equal(second.status, 412);
  assert.deepEqual(await second.json(), { code: "blob_already_exists" });
  assert.equal(Buffer.from(bucket.objects.get(key)).toString("utf8"), "ciphertext1");
});

test("rejects mismatched operator_id prefix with 403", async () => {
  const { privateKey, publicKeyB64 } = await generateKeyPair();
  const token = await mintToken(privateKey, { operator_id: OPERATOR_A });
  const env = { EVIDENCE_BUCKET: makeFakeBucket(), WORKER_TOKEN_PUBLIC_KEY_B64: publicKeyB64 };
  const key = `deployments/${DEPLOYMENT_ID}/operators/${OPERATOR_B}/blobs/${SHA256_A}`;

  const resp = await worker.fetch(
    new Request(`https://evidence.example.invalid/${key}`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Length": "4" },
      body: "test",
    }),
    env,
  );
  assert.equal(resp.status, 403);
  assert.deepEqual(await resp.json(), { code: "operator_prefix_mismatch" });
});

test("rejects non-PUT methods with 405 and maps R2 exceptions to 503", async () => {
  const { privateKey, publicKeyB64 } = await generateKeyPair();
  const token = await mintToken(privateKey);
  const failingBucket = {
    async put() {
      throw new Error("R2 transient failure");
    },
  };
  const env = { EVIDENCE_BUCKET: failingBucket, WORKER_TOKEN_PUBLIC_KEY_B64: publicKeyB64 };
  const key = `deployments/${DEPLOYMENT_ID}/operators/${OPERATOR_A}/blobs/${SHA256_A}`;

  for (const method of ["GET", "HEAD", "POST", "DELETE"]) {
    const resp = await worker.fetch(
      new Request(`https://evidence.example.invalid/${key}`, { method }),
      env,
    );
    assert.equal(resp.status, 405);
  }

  const errResp = await worker.fetch(
    new Request(`https://evidence.example.invalid/${key}`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Length": "4" },
      body: "data",
    }),
    env,
  );
  assert.equal(errResp.status, 503);
  assert.deepEqual(await errResp.json(), { code: "evidence_storage_unavailable" });
});

test("rejects expired token (401), oversized payload (413), and invalid key (400)", async () => {
  const { privateKey, publicKeyB64 } = await generateKeyPair();
  const env = { EVIDENCE_BUCKET: makeFakeBucket(), WORKER_TOKEN_PUBLIC_KEY_B64: publicKeyB64 };
  const key = `deployments/${DEPLOYMENT_ID}/operators/${OPERATOR_A}/blobs/${SHA256_A}`;

  const expired = await mintToken(privateKey, { exp: Math.floor(Date.now() / 1000) - 10 });
  const rExpired = await worker.fetch(
    new Request(`https://evidence.example.invalid/${key}`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${expired}`, "Content-Length": "4" },
      body: "data",
    }),
    env,
  );
  assert.equal(rExpired.status, 401);

  const valid = await mintToken(privateKey);
  const rOversize = await worker.fetch(
    new Request(`https://evidence.example.invalid/${key}`, {
      method: "PUT",
      headers: {
        Authorization: `Bearer ${valid}`,
        "Content-Length": String(MAX_BODY_BYTES + 1),
      },
      body: "x",
    }),
    env,
  );
  assert.equal(rOversize.status, 413);

  const rBadKey = await worker.fetch(
    new Request(`https://evidence.example.invalid/not/a/valid/key`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${valid}`, "Content-Length": "4" },
      body: "data",
    }),
    env,
  );
  assert.equal(rBadKey.status, 400);
});
