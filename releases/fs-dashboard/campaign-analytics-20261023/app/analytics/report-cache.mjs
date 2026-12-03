// Each report owns its successful responses and admits one backend read at a time.
export function cacheReportWindows(read, clock, busyMessage) {
  const cache = new Map();
  let pending;

  return function query(request, refresh) {
    const key = JSON.stringify(request);
    const cached = cache.get(key);
    if (!refresh && cached && clock() - cached.at < 600000) {
      return {status: 200, body: cached.body};
    }
    if (pending) {
      if (pending.key === key) return pending.work;
      return {status: 503, body: {status: 'busy', message: busyMessage}};
    }

    // Reserve the slot before invoking a reader that may fail synchronously.
    const work = Promise.resolve().then(() => read(request)).then(response => {
      if (response.status === 200) {
        if (cache.size >= 32) cache.clear();
        cache.set(key, {at: clock(), body: response.body});
      }
      return response;
    }).finally(() => { pending = undefined; });
    pending = {key, work};
    return work;
  };
}
