// The page's own `Function`, for the function a CALLER hands to `evaluate`: it is about
// the page's variables, which only code compiled in the page's global sees. Where this
// bundle has a world of its own that global is reached through the Xray's waiver, read
// here and only here, at the call that opted into the page's world: a page accessor on
// `window.Function` then runs for the caller's script, which is about to run in the
// page anyway, and never for a boot, a read or an action of ours. Where the driver
// shares the page's world, `B.F` already is the page's. Measured on 159.0-beta.43 under
// `script-src 'nonce-...'` without 'unsafe-eval': a function compiled through the waiver
// is not refused, because the driver calls this bundle with the page's policy lifted
// for the length of the call.
function pageFunction() {
  return B.ownWorld ? document.defaultView.wrappedJSObject.Function : B.F;
}

// The user's own script is the ONE thing here allowed to be asynchronous, because
// it is not ours to constrain. The envelope is a top-level promise, which the
// caller's serializer awaits; the Python side bounds it with a real clock.
function evalWithIds(store, a) {
  // Index walk plus plain index writes: `for...of` over the argument array would
  // read the page's own iterator protocol, and `push` its own array method.
  const ids = a.ids;
  const els = [];
  for (let i = 0; i < ids.length; i++) {
    const el = pick(store, ids[i]);
    if (!el) return { ok: false, err: 'unknown', id: ids[i] };
    els[els.length] = el;
  }
  // `a.page` is a caller's own function, compiled in the page's world; anything else
  // is a read of ours and stays in this one, compiled by `B.F`, where the page has no
  // say in what it answers. Either way the elements are this store's, and each
  // reaches the function as itself.
  let Compiler;
  try {
    Compiler = a.page === true ? pageFunction() : B.F;
  } catch (e) {
    return { ok: false, err: 'page_function', msg: String((e && e.message) || e) };
  }
  let fn;
  try {
    fn = new Compiler('return (' + a.src + ')')();
  } catch (e) {
    return { ok: false, err: 'syntax', msg: String((e && e.message) || e) };
  }
  if (typeof fn !== 'function') return { ok: false, err: 'not_function' };
  // Both promise primitives come from the boot table: `Promise.resolve` and
  // `Promise.prototype.then` are as replaceable as any other global. A promise or a
  // thenable of the page's is adopted from here, whatever the page did to `then`:
  // measured on 159.0-beta.43 with a replacement that calls its reactions itself.
  const ran = B.pthen.call(B.presolve(), () => B.apply(fn, null, els));
  return B.pthen.call(
    ran,
    (value) => ({ ok: true, value: a.page === true ? serializable(value) : value }),
    (e) => ({ ok: false, err: 'script', msg: String((e && e.message) || e) })
  );
}

// The first DOM object inside `value`, in the order the driver's serializer walks
// (array index, then own keys): its marker followed by the path to it, innermost key
// first, or null. The value is the page's, read from this world: `B.xray` asks the
// engine what each object is, so no prototype the page replaced has a say, and every
// helper is the boot table's. A getter that throws is skipped, as the serializer
// skips it.
function domPath(value, seen) {
  if (value === null || typeof value !== 'object') return null;
  const native = B.xray(value);
  if (native instanceof Window) return ['ref: <Window>'];
  if (native instanceof Document) return ['ref: <Document>'];
  if (native instanceof Node) return ['ref: <Node>'];
  if (B.isView(value) || B.wmGet.call(seen, value)) return null;
  B.wmSet.call(seen, value, true);
  const list = B.isArray(value);
  const keys = list ? value : B.keys(value);
  for (let i = 0; i < keys.length; i++) {
    let child;
    try {
      child = list ? value[i] : value[keys[i]];
    } catch (e) {
      continue;
    }
    const found = domPath(child, seen);
    if (found) {
      found[found.length] = list ? i : keys[i];
      return found;
    }
  }
  return null;
}

// What the serializer is handed in place of a result holding a DOM object: the marker,
// where it sits, and nothing else. The driver serializes in THIS world and names a DOM
// object (`ref: <Node>`) by an `instanceof` that an object of the page's world does not
// pass from here: measured on 159.0-beta.43, a node a caller's function returned came
// back as `{}`, the window as a circular structure and the document as a dump of
// itself. A result holding none goes through untouched, and so does every result where
// the driver shares the page's world, whose serializer already names them.
function serializable(value) {
  if (!B.ownWorld) return value;
  let found;
  try {
    found = domPath(value, new B.WeakMap());
  } catch (e) {
    return value;
  }
  if (!found) return value;
  let stand = found[0];
  for (let i = 1; i < found.length; i++) {
    const key = found[i];
    if (typeof key !== 'number') {
      stand = { [key]: stand };
      continue;
    }
    const list = [];
    for (let j = 0; j < key; j++) list[j] = null;
    list[key] = stand;
    stand = list;
  }
  return stand;
}

// Which of `a.ids` hold a vault secret, for the one value reader outside this bundle
// (`reads/value.js`, compiled in a global scope where the mark is out of reach).
function vaultFilledIds(store, a) {
  const ids = a.ids;
  const out = [];
  for (let i = 0; i < ids.length; i++) {
    const el = pick(store, ids[i]);
    out[out.length] = el ? vaultFilled(el) : false;
  }
  return { ok: true, flags: out };
}

const store = {
  v: 1,
  n: 0,
  byId: new B.Map(),
  byEl: new B.WeakMap(),
  ops: {
    capture: guard((a) => {
      sweep(store);
      return buildTree(store, a);
    }),
    locate: guard((a) => {
      sweep(store);
      return locate(store, a);
    }),
    resolve: guard((a) => resolveOne(store, a)),
    // The only op that reads no element id, so it needs neither the store nor a sweep.
    extract: guard((a) => extract(a)),
    scrollTo: guard((a) => scrollTo(store, a)),
    prepareFill: guard((a) => prepareFill(store, a)),
    vaultFilled: guard((a) => vaultFilledIds(store, a)),
    focusHeld: guard((a) => focusHeld(store, a)),
    holdsTyped: guard((a) => holdsTyped(store, a)),
    selectOptions: guard((a) => selectOptions(store, a)),
    selectOption: guard((a) => selectOption(store, a)),
    setFiles: guard((a) => setFiles(store, a)),
    // Guarded like every other op. The wrapper is transparent to the promise this one
    // returns (rejection is already folded into the envelope by `pthen` above); what
    // it catches is a SYNCHRONOUS throw before that promise exists, which would
    // otherwise cross the boundary as a raw driver error the Python side misreads.
    evaluate: guard((a) => evalWithIds(store, a)),
  },
};

return store;
