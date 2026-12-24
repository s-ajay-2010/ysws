/**
 * Tables. They mirror the Django backend's models (same columns, same
 * constraints) so the two backends behave the same way; they are not meant to
 * share one database.
 *
 * Append-only tables (`ledger_entries`, `audit_events`) are also guarded by
 * triggers in the migrations, so even raw SQL cannot rewrite history.
 */
import { sql } from "drizzle-orm";
import {
  boolean,
  check,
  index,
  integer,
  jsonb,
  numeric,
  pgTable,
  real,
  serial,
  text,
  timestamp,
  uniqueIndex,
  varchar,
} from "drizzle-orm/pg-core";

const ts = (name: string) => timestamp(name, { withTimezone: true, mode: "date" });

export const users = pgTable(
  "users",
  {
    id: serial("id").primaryKey(),
    hcaId: varchar("hca_id", { length: 191 }).notNull().unique(),
    email: varchar("email", { length: 254 }).unique(),
    displayName: varchar("display_name", { length: 150 }).notNull().default(""),
    slackId: varchar("slack_id", { length: 64 }).unique(),
    addressStreet: varchar("address_street", { length: 255 }).notNull().default(""),
    addressCity: varchar("address_city", { length: 100 }).notNull().default(""),
    addressRegion: varchar("address_region", { length: 100 }).notNull().default(""),
    addressPostalCode: varchar("address_postal_code", { length: 20 }).notNull().default(""),
    addressCountry: varchar("address_country", { length: 64 }).notNull().default(""),
    role: varchar("role", { length: 16 }).notNull().default("user"),
    isReviewer: boolean("is_reviewer").notNull().default(false),
    verificationStatus: varchar("verification_status", { length: 32 }).notNull().default(""),
    isEligible: boolean("is_eligible").notNull().default(false),
    isBanned: boolean("is_banned").notNull().default(false),
    bannedReason: varchar("banned_reason", { length: 300 }).notNull().default(""),
    isActive: boolean("is_active").notNull().default(true),
    dateJoined: ts("date_joined").notNull().defaultNow(),
    lastLogin: ts("last_login"),
  },
  (t) => [check("users_role_valid", sql`${t.role} in ('user', 'admin')`), index("users_role_idx").on(t.role)],
);

/** Server-side sessions. `id` is the SHA-256 of the cookie value, never the value. */
export const sessions = pgTable(
  "sessions",
  {
    id: varchar("id", { length: 64 }).primaryKey(),
    userId: integer("user_id").references(() => users.id, { onDelete: "cascade" }),
    data: jsonb("data").$type<Record<string, unknown>>().notNull().default({}),
    expiresAt: ts("expires_at").notNull(),
  },
  (t) => [index("sessions_user_idx").on(t.userId), index("sessions_expires_idx").on(t.expiresAt)],
);

export const hackatimeAccounts = pgTable(
  "hackatime_accounts",
  {
    id: serial("id").primaryKey(),
    userId: integer("user_id")
      .notNull()
      .unique()
      .references(() => users.id, { onDelete: "cascade" }),
    hackatimeUserId: varchar("hackatime_user_id", { length: 64 }).notNull().default(""),
    /** Encrypted (Fernet, FIELD_ENCRYPTION_KEYS); "" when disconnected. */
    accessToken: text("access_token").notNull().default(""),
    scopes: varchar("scopes", { length: 256 }).notNull().default(""),
    githubUsername: varchar("github_username", { length: 128 }).notNull().default(""),
    slackId: varchar("slack_id", { length: 64 }).notNull().default(""),
    trustLevel: varchar("trust_level", { length: 32 }).notNull().default(""),
    createdAt: ts("created_at").notNull().defaultNow(),
    updatedAt: ts("updated_at").notNull().defaultNow(),
  },
  // One Hackatime identity backs at most one account.
  (t) => [uniqueIndex("hackatime_identity_linked_once").on(t.hackatimeUserId).where(sql`${t.hackatimeUserId} <> ''`)],
);

export const projects = pgTable(
  "projects",
  {
    id: serial("id").primaryKey(),
    userId: integer("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    extra: jsonb("extra").$type<Record<string, unknown>>().notNull().default({}),
    name: varchar("name", { length: 120 }).notNull(),
    description: text("description").notNull().default(""),
    repoUrl: varchar("repo_url", { length: 500 }).notNull().default(""),
    demoUrl: varchar("demo_url", { length: 500 }).notNull().default(""),
    state: varchar("state", { length: 32 }).notNull().default("draft"),
    checkStatus: varchar("check_status", { length: 16 }).notNull().default("inconclusive"),
    checkReasons: jsonb("check_reasons").$type<string[]>().notNull().default([]),
    languageRatio: real("language_ratio"),
    totalSeconds: integer("total_seconds"),
    sourceFiles: integer("source_files"),
    totalFiles: integer("total_files"),
    lastCheckedAt: ts("last_checked_at"),
    reviewerNotes: text("reviewer_notes").notNull().default(""),
    createdAt: ts("created_at").notNull().defaultNow(),
    updatedAt: ts("updated_at").notNull().defaultNow(),
  },
  (t) => [
    index("projects_user_state_idx").on(t.userId, t.state),
    check("projects_state_valid", sql`${t.state} in ('draft', 'in_review', 'needs_checkpoint', 'approved', 'rejected')`),
  ],
);

/** A Hackatime project counts towards at most one of its owner's projects. */
export const hackatimeLinks = pgTable(
  "hackatime_links",
  {
    id: serial("id").primaryKey(),
    projectId: integer("project_id")
      .notNull()
      .references(() => projects.id, { onDelete: "cascade" }),
    userId: integer("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    name: varchar("name", { length: 200 }).notNull(),
    createdAt: ts("created_at").notNull().defaultNow(),
  },
  (t) => [uniqueIndex("hackatime_project_linked_once").on(t.userId, t.name)],
);

/** The current submission of one project to Ari. */
export const reviews = pgTable("reviews", {
  id: serial("id").primaryKey(),
  projectId: integer("project_id")
    .notNull()
    .unique()
    .references(() => projects.id, { onDelete: "cascade" }),
  ariId: varchar("ari_id", { length: 64 }).notNull().default(""),
  status: varchar("status", { length: 16 }).notNull().default("pending"),
  version: integer("version").notNull().default(1),
  approvedSeconds: integer("approved_seconds"),
  lastEvent: varchar("last_event", { length: 64 }).notNull().default(""),
  submittedAt: ts("submitted_at").notNull().defaultNow(),
  decidedAt: ts("decided_at"),
  updatedAt: ts("updated_at").notNull().defaultNow(),
});

/** One webhook delivery. The unique id is what makes replays harmless. */
export const ariDeliveries = pgTable("ari_deliveries", {
  id: serial("id").primaryKey(),
  deliveryId: varchar("delivery_id", { length: 128 }).notNull().unique(),
  event: varchar("event", { length: 64 }).notNull().default(""),
  externalId: varchar("external_id", { length: 64 }).notNull().default(""),
  receivedAt: ts("received_at").notNull().defaultNow(),
});

/** Append-only currency movements; a balance is the sum of `amount`. */
export const ledgerEntries = pgTable(
  "ledger_entries",
  {
    id: serial("id").primaryKey(),
    userId: integer("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    // RESTRICT: a paid project must not disappear while its credit stays.
    projectId: integer("project_id").references(() => projects.id, { onDelete: "restrict" }),
    kind: varchar("kind", { length: 16 }).notNull(),
    seconds: integer("seconds").notNull().default(0),
    amount: integer("amount").notNull(),
    reason: varchar("reason", { length: 200 }).notNull().default(""),
    multiplier: numeric("multiplier", { precision: 8, scale: 4 }).notNull().default("1"),
    details: jsonb("details").$type<Record<string, unknown>>().notNull().default({}),
    idempotencyKey: varchar("idempotency_key", { length: 64 }).unique(),
    createdAt: ts("created_at").notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("ledger_one_credit_per_ship").on(t.projectId, t.kind),
    check("ledger_amount_nonzero", sql`${t.amount} <> 0`),
    check("ledger_kind_valid", sql`${t.kind} in ('ship', 'purchase', 'refund', 'adjustment', 'review_pay')`),
    index("ledger_user_idx").on(t.userId),
  ],
);

export const shopItems = pgTable(
  "shop_items",
  {
    id: serial("id").primaryKey(),
    name: varchar("name", { length: 120 }).notNull(),
    description: text("description").notNull().default(""),
    price: integer("price").notNull(),
    hoursEquivalent: numeric("hours_equivalent", { precision: 8, scale: 2 }).notNull().default("0"),
    stock: integer("stock").notNull().default(0),
    image: varchar("image", { length: 500 }).notNull().default(""),
    isActive: boolean("is_active").notNull().default(true),
    createdAt: ts("created_at").notNull().defaultNow(),
    updatedAt: ts("updated_at").notNull().defaultNow(),
  },
  (t) => [check("shop_item_price_ok", sql`${t.price} >= 0`), check("shop_item_stock_ok", sql`${t.stock} >= 0`)],
);

export const orders = pgTable(
  "orders",
  {
    id: serial("id").primaryKey(),
    userId: integer("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    itemId: integer("item_id")
      .notNull()
      .references(() => shopItems.id, { onDelete: "restrict" }),
    quantity: integer("quantity").notNull(),
    unitPrice: integer("unit_price").notNull(),
    totalAmount: integer("total_amount").notNull(),
    state: varchar("state", { length: 16 }).notNull().default("pending"),
    idempotencyKey: varchar("idempotency_key", { length: 64 }).notNull().default(""),
    refundedAmount: integer("refunded_amount").notNull().default(0),
    createdAt: ts("created_at").notNull().defaultNow(),
    placedAt: ts("placed_at").notNull().defaultNow(),
    updatedAt: ts("updated_at").notNull().defaultNow(),
    fulfilledAt: ts("fulfilled_at"),
    fulfillmentMethod: varchar("fulfillment_method", { length: 16 }).notNull().default(""),
    fulfilledById: integer("fulfilled_by_id").references(() => users.id, { onDelete: "set null" }),
    fulfilledByName: varchar("fulfilled_by_name", { length: 150 }).notNull().default(""),
    cancelledAt: ts("cancelled_at"),
    closedAt: ts("closed_at"),
  },
  (t) => [
    uniqueIndex("shop_one_order_per_idempotency_key").on(t.userId, t.idempotencyKey).where(sql`${t.idempotencyKey} <> ''`),
    check("shop_order_quantity_ok", sql`${t.quantity} >= 1`),
    index("orders_user_state_idx").on(t.userId, t.state),
  ],
);

/** Append-only: who did what, to which object, under which request. */
export const auditEvents = pgTable(
  "audit_events",
  {
    id: serial("id").primaryKey(),
    action: varchar("action", { length: 64 }).notNull(),
    source: varchar("source", { length: 16 }).notNull().default("web"),
    // No foreign key: the append-only trigger forbids the UPDATE that
    // ON DELETE SET NULL would need, and history must outlive accounts.
    actorId: integer("actor_id"),
    actorRole: varchar("actor_role", { length: 16 }).notNull().default(""),
    targetType: varchar("target_type", { length: 64 }).notNull().default(""),
    targetId: varchar("target_id", { length: 64 }).notNull().default(""),
    requestId: varchar("request_id", { length: 64 }).notNull().default(""),
    ipAddress: varchar("ip_address", { length: 64 }),
    userAgent: varchar("user_agent", { length: 256 }).notNull().default(""),
    metadata: jsonb("metadata").$type<Record<string, unknown>>().notNull().default({}),
    createdAt: ts("created_at").notNull().defaultNow(),
  },
  (t) => [index("audit_target_idx").on(t.targetType, t.targetId), index("audit_action_idx").on(t.action, t.createdAt)],
);

/** Fixed-window rate-limit counters, shared by every server process. */
export const rateLimits = pgTable("rate_limits", {
  key: varchar("key", { length: 200 }).primaryKey(),
  count: integer("count").notNull(),
  windowEnds: ts("window_ends").notNull(),
});

export type User = typeof users.$inferSelect;
export type Project = typeof projects.$inferSelect;
export type Review = typeof reviews.$inferSelect;
export type LedgerEntry = typeof ledgerEntries.$inferSelect;
export type ShopItem = typeof shopItems.$inferSelect;
export type Order = typeof orders.$inferSelect;
export type HackatimeAccount = typeof hackatimeAccounts.$inferSelect;
