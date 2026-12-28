import { sqliteTable, text, integer } from 'drizzle-orm/sqlite-core';
export const aiRateBuckets = sqliteTable('ai_rate_buckets', {
  bucket: text('bucket').primaryKey(), count: integer('count').notNull(), expires: integer('expires').notNull(),
});
