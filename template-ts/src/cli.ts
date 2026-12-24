/**
 * Operator commands.
 *   npm run cli -- make-admin <email | slack id | hca id>
 *   npm run cli -- gen-key
 * Role changes made here are audited with source "system".
 */
import { eq, or } from "drizzle-orm";
import { loadConfig } from "./config.js";
import { connect } from "./db/index.js";
import { users } from "./db/schema.js";
import { Encryptor, randomToken } from "./lib/crypto.js";
import { setRole } from "./services/accounts.js";

async function main(): Promise<void> {
  const [command, arg] = process.argv.slice(2);
  if (command === "gen-key") {
    console.log(Buffer.from(randomToken(32), "base64url").toString("base64url").padEnd(44, "="));
    return;
  }
  if (command !== "make-admin" || !arg) {
    console.error("usage: cli make-admin <email|slack id|hca id> | cli gen-key");
    process.exit(2);
  }
  const config = loadConfig();
  const { db, close } = connect(config.databaseUrl);
  try {
    const [user] = await db.select().from(users).where(or(eq(users.email, arg.toLowerCase()), eq(users.slackId, arg), eq(users.hcaId, arg)));
    if (!user) throw new Error("No such account: they must sign in once first.");
    await setRole({ db, config, enc: new Encryptor(config.encryptionKeys) }, null, user.id, "admin", "cli make-admin", null);
    console.log(`user ${user.id} is now an admin`);
  } finally {
    await close();
  }
}

main().catch((err) => {
  console.error(err instanceof Error ? err.message : err);
  process.exit(1);
});
