import { serve } from "@hono/node-server";
import { createApp } from "./app.js";
import { ConfigError, loadConfig } from "./config.js";
import { connect } from "./db/index.js";
import { Encryptor } from "./lib/crypto.js";
import { SpecError } from "./spec.js";

function boot() {
  try {
    const config = loadConfig();
    const { db, close } = connect(config.databaseUrl);
    const app = createApp({ db, config, enc: new Encryptor(config.encryptionKeys) });
    const server = serve({ fetch: app.fetch, port: config.port, hostname: process.env.HOST || "0.0.0.0" }, (info) => {
      console.log(`${config.program.name} backend listening on :${info.port}`);
    });
    const stop = () => server.close(() => void close().then(() => process.exit(0)));
    process.on("SIGTERM", stop);
    process.on("SIGINT", stop);
  } catch (err) {
    if (err instanceof ConfigError || err instanceof SpecError) {
      console.error(err.message);
      process.exit(1);
    }
    throw err;
  }
}

boot();
