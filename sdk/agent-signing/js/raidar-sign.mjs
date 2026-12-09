// raidar-sign: sign your AI agent's HTTP requests with Web Bot Auth (HTTP Message Signatures, RFC 9421).
// Node 18+ (built-in crypto, no dependencies). Apache-2.0.
//
//   import { Signer } from "./raidar-sign.mjs";
//   const s = Signer.generate();                       // once; keep s.privateKeyPem() secret
//   s.directoryJson();                                  // publish at https://<your-domain>/.well-known/http-message-signatures-directory
//   const headers = s.headers("https://example.com/page", "https://<your-domain>/.well-known/http-message-signatures-directory");
//   await fetch("https://example.com/page", { headers });
import crypto from "node:crypto";

const b64u = (buf) => Buffer.from(buf).toString("base64url");

export class Signer {
  constructor(privateKey) {
    this.privateKey = privateKey;
    const jwk = crypto.createPublicKey(privateKey).export({ format: "jwk" });
    this.jwk = { kty: "OKP", crv: "Ed25519", x: jwk.x };
    const members = JSON.stringify({ crv: "Ed25519", kty: "OKP", x: jwk.x });   // RFC 7638 order
    this.keyid = b64u(crypto.createHash("sha256").update(members).digest());
  }
  static generate() { return new Signer(crypto.generateKeyPairSync("ed25519").privateKey); }
  static fromPrivateKeyPem(pem) { return new Signer(crypto.createPrivateKey(pem)); }
  privateKeyPem() { return this.privateKey.export({ format: "pem", type: "pkcs8" }); }
  directoryJson() { return JSON.stringify({ keys: [this.jwk] }); }
  headers(url, directoryUrl, ttlS = 300, now = Math.floor(Date.now() / 1000)) {
    const authority = new URL(url).host.toLowerCase();
    const agent = `"${directoryUrl}"`;
    const params = `("@authority" "signature-agent";key="sig1");created=${now};expires=${now + ttlS};` +
      `keyid="${this.keyid}";alg="ed25519";nonce="${b64u(crypto.randomBytes(16))}";tag="web-bot-auth"`;
    const base = `"@authority": ${authority}\n"signature-agent";key="sig1": ${agent}\n"@signature-params": ${params}`;
    const sig = crypto.sign(null, Buffer.from(base), this.privateKey).toString("base64");
    return { "Signature-Agent": `sig1=${agent}`, "Signature-Input": `sig1=${params}`, Signature: `sig1=:${sig}:` };
  }
}
