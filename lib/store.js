// Storage behind one small interface, so the handlers never touch the
// storage vendor's API and tests can run on a Map.
//
//   get(key)      -> the stored object, or null
//   put(key, obj) -> saves, replacing what was there
//   del(key)      -> deletes; a missing key is fine
//   list(prefix)  -> [{ key, savedAt: Date }]

export function memoryStore(clock = () => new Date()) {
  const items = new Map();
  return {
    items,
    async get(key) {
      const hit = items.get(key);
      return hit ? JSON.parse(hit.json) : null;
    },
    async put(key, value) {
      items.set(key, { json: JSON.stringify(value), savedAt: clock() });
    },
    async del(key) {
      items.delete(key);
    },
    async list(prefix) {
      return [...items.entries()]
        .filter(([key]) => key.startsWith(prefix))
        .map(([key, item]) => ({ key, savedAt: item.savedAt }));
    },
  };
}

// The live store: one private blob per record. The package is imported only
// here and only when a request needs it.
export function blobStore(token) {
  const sdk = () => import('@vercel/blob');
  return {
    async get(key) {
      const { get } = await sdk();
      // useCache false so a record deleted a moment ago is not served again.
      const result = await get(key, { access: 'private', useCache: false, token });
      if (!result || !result.stream) {
        return null;
      }
      return JSON.parse(await new Response(result.stream).text());
    },
    async put(key, value) {
      const { put } = await sdk();
      await put(key, JSON.stringify(value), {
        access: 'private',
        addRandomSuffix: false,
        allowOverwrite: true,
        contentType: 'application/json',
        token,
      });
    },
    async del(key) {
      const { del } = await sdk();
      await del(key, { token });
    },
    async list(prefix) {
      const { list } = await sdk();
      const found = [];
      let cursor;
      do {
        const page = await list({ prefix, cursor, token });
        for (const blob of page.blobs) {
          found.push({ key: blob.pathname, savedAt: new Date(blob.uploadedAt) });
        }
        cursor = page.hasMore ? page.cursor : undefined;
      } while (cursor);
      return found;
    },
  };
}
