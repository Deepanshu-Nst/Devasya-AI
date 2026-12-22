import pg from "pg";

export interface Queryable {
  query<R extends pg.QueryResultRow = pg.QueryResultRow>(
    text: string,
    values?: unknown[],
  ): Promise<pg.QueryResult<R>>;
}

/** A checked-out connection. `release(true)` discards a broken connection. */
export interface PooledClient extends Queryable {
  release(destroy?: boolean): void;
}

/** Anything that can hand out a dedicated connection (`pg.Pool` does). */
export interface Connectable {
  connect(): Promise<PooledClient>;
}

export interface Database extends Queryable, Connectable {
  end(): Promise<void>;
}

/**
 * Runs `fn` in one transaction on one dedicated connection. Commits when `fn` resolves and
 * rolls back (then rethrows) when it throws. The connection is always returned to the pool.
 */
export async function withTransaction<T>(
  db: Connectable,
  fn: (tx: Queryable) => Promise<T>,
): Promise<T> {
  const client = await db.connect();
  let broken = false;
  try {
    await client.query("BEGIN");
    const result = await fn(client);
    await client.query("COMMIT");
    return result;
  } catch (error) {
    try {
      await client.query("ROLLBACK");
    } catch {
      broken = true; // the connection is unusable; do not return it to the pool
    }
    throw error;
  } finally {
    client.release(broken);
  }
}

/**
 * Creates the pool for the least-privilege `devasya_collab` role. The connection
 * string comes from COLLAB_DATABASE_URL and is never logged.
 */
export function createDatabase(connectionString: string, max: number): Database {
  const pool = new pg.Pool({
    connectionString,
    max,
    connectionTimeoutMillis: 5000,
    idleTimeoutMillis: 30000,
    statement_timeout: 10000,
    application_name: "devasya-collab",
  });
  // An idle client error must not crash the process; the next query reports it.
  pool.on("error", () => undefined);
  return {
    query: <R extends pg.QueryResultRow>(text: string, values?: unknown[]) =>
      pool.query<R>(text, values),
    connect: () => pool.connect(),
    end: () => pool.end(),
  };
}
