/** Resolve the full candidate set before inferring uniqueness or absence. */
export async function choicePages<T>(
  read: (cursor?: string) => Promise<{ items: T[]; nextCursor?: string | null }>,
) {
  const items: T[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await read(cursor);
    items.push(...page.items);
    cursor = page.nextCursor ?? undefined;
    if (cursor && seen.has(cursor)) throw new Error("The list changed. Reload to try again.");
    if (cursor) seen.add(cursor);
  } while (cursor);
  return { items };
}
