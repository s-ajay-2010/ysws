/**
 * Encryption at rest, compatible with Python's `cryptography` MultiFernet
 * (what the Django backend uses), so the same FIELD_ENCRYPTION_KEYS work.
 *
 * Fernet token: 0x80 | timestamp (8 bytes BE) | IV (16) | AES-128-CBC
 * ciphertext | HMAC-SHA256 over everything before it. The key is 32 bytes of
 * urlsafe base64: the first half signs, the second half encrypts. The first
 * configured key encrypts; every key can decrypt, so keys can be rotated.
 */
import { createCipheriv, createDecipheriv, createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";

interface Key { signing: Buffer; encryption: Buffer }

function parseKey(key: string): Key {
  const raw = Buffer.from(key, "base64url");
  if (raw.length !== 32) throw new Error("a Fernet key must be 32 bytes of urlsafe base64");
  return { signing: raw.subarray(0, 16), encryption: raw.subarray(16) };
}

export class Encryptor {
  private readonly keys: Key[];

  constructor(keys: string[]) {
    if (!keys.length) throw new Error("FIELD_ENCRYPTION_KEYS is not configured");
    this.keys = keys.map(parseKey);
  }

  /** Ciphertext for `value`; empty values are stored unchanged. */
  encrypt(value: string, now = Date.now(), iv: Buffer = randomBytes(16)): string {
    if (!value) return "";
    const key = this.keys[0]!;
    const cipher = createCipheriv("aes-128-cbc", key.encryption, iv);
    const ciphertext = Buffer.concat([cipher.update(value, "utf8"), cipher.final()]);
    const header = Buffer.alloc(9);
    header[0] = 0x80;
    header.writeBigUInt64BE(BigInt(Math.floor(now / 1000)), 1);
    const body = Buffer.concat([header, iv, ciphertext]);
    const mac = createHmac("sha256", key.signing).update(body).digest();
    return Buffer.concat([body, mac]).toString("base64url").padEnd(Math.ceil((body.length + 32) / 3) * 4, "=");
  }

  /** Plaintext of `token`; throws when no configured key fits. */
  decrypt(token: string): string {
    if (!token) return "";
    const data = Buffer.from(token, "base64url");
    if (data.length < 1 + 8 + 16 + 16 + 32 || data[0] !== 0x80) throw new Error("could not decrypt value");
    const body = data.subarray(0, data.length - 32);
    const mac = data.subarray(data.length - 32);
    for (const key of this.keys) {
      const expected = createHmac("sha256", key.signing).update(body).digest();
      if (!timingSafeEqual(expected, mac)) continue;
      try {
        const decipher = createDecipheriv("aes-128-cbc", key.encryption, body.subarray(9, 25));
        return Buffer.concat([decipher.update(body.subarray(25)), decipher.final()]).toString("utf8");
      } catch {
        break;
      }
    }
    throw new Error("could not decrypt value");
  }
}

export const randomToken = (bytes = 32): string => randomBytes(bytes).toString("base64url");
export const sha256 = (value: string | Buffer): string => createHash("sha256").update(value).digest("hex");

/** Constant-time comparison of two strings (false when either is empty). */
export function safeEqual(a: string, b: string): boolean {
  if (!a || !b) return false;
  const left = Buffer.from(a, "utf8");
  const right = Buffer.from(b, "utf8");
  return left.length === right.length && timingSafeEqual(left, right);
}

/** `(verifier, challenge)` for PKCE's S256 method. */
export function pkcePair(): { verifier: string; challenge: string } {
  const verifier = randomToken(64);
  return { verifier, challenge: createHash("sha256").update(verifier, "ascii").digest("base64url") };
}
