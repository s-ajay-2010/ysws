import type { Config } from "./config.js";
import type { Db } from "./db/index.js";
import type { User } from "./db/schema.js";
import type { Encryptor } from "./lib/crypto.js";
import type { RequestInfo } from "./lib/request.js";
import type { Session } from "./lib/session.js";

/** What every service needs: the database, the settings and the key ring. */
export interface Deps {
  db: Db;
  config: Config;
  enc: Encryptor;
}

export type AppEnv = {
  Variables: {
    deps: Deps;
    req: RequestInfo;
    session: Session;
    user: User | null;
  };
};
