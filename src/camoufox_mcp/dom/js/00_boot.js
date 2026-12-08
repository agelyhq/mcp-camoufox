// Built-ins captured once, at boot, and called through saved references.
//
// What the capture covers, exactly: the primitives listed in B, plus the handful of
// constructors 60_actions.js captures the same way at the top of its own file. A page
// that replaces any of THOSE after this file runs does not see the calls that go
// through them.
//
// Named, so the boundary is a fact rather than a promise: the Map/WeakMap/WeakRef/Set
// table primitives and the map iterator, the query, geometry, style and scroll entry
// points, the numeric helpers (parseInt, parseFloat, Math.min, Math.max), the promise
// primitives the evaluate envelope is built from, the `Reflect.apply` that calls a
// function inside it and the 4 helpers that look a caller's result over
// (XPCNativeWrapper, Array.isArray, Object.keys, ArrayBuffer.isView), the anchor
// pathname getter, the 7
// accessors the markup read serialises a document with (querySelector,
// documentElement, cloneNode, remove, outerHTML, innerText, textContent), and the
// event, file, transfer, selection and range constructors the action ops use. No file
// in this bundle uses `for...of` or an Array.prototype method, so no page-owned
// iterator protocol is read either. tests/test_observability_boundary.py hooks a
// sample of these after boot and asserts the page's own tally stays empty, and
// tests/test_get_html.py does the same for the markup read, where a replacement was
// not merely visible: it decided what came back.
//
// What the capture does NOT cover, named just as plainly: the per-element accessors
// every walk reads straight off each node (`getAttribute`, `tagName`, `value`,
// `textContent`, `children`, `labels`, ...). They are not routed through B, so a page
// that replaces one of them does count our reads. `textContent` is in both halves and
// that is not a contradiction: the markup read calls the captured getter, the walk
// reads the property off the node, and only the first of those is covered. That is the
// boundary as it stands; this comment states it rather than rounding it up to
// completeness.
//
// What NO capture can cover, where the driver shares the page's world (browser builds
// up to 152): a page that patches a built-in BEFORE our first evaluate. From the 159
// build the driver evaluates this bundle in a world of its own, a sandbox over the
// page's window seen through Xray vision. `window` is then that world's global, every
// built-in below is that world's, and a page's patch, early or late, is not on them:
// the table becomes a second line instead of the only one.
//
// Nothing here is written to the document, to `window`, or as a symbol.
const B = (() => {
  const w = window;
  // The page's own global. In a world of the driver's, the document's view is the
  // page's window behind an Xray and `w` is not it: the Xray's waiver is then the 1
  // way to the page's own JavaScript. It is taken for exactly 1 thing, `pageF` below.
  // Where the driver shares the page's world the view IS `w`, and nothing is waived.
  // Measured on 159.0-beta.43 under `script-src 'nonce-...'` without 'unsafe-eval': a
  // function compiled through the waiver is not refused, because the driver calls
  // this bundle with the page's policy lifted for the length of the call.
  const view = document.defaultView;
  const page = view && view !== w && view.wrappedJSObject ? view.wrappedJSObject : w;
  // One accessor, taken off the first prototype that owns it. `innerText` sits on
  // HTMLElement in this engine and on Element in the current specification, and a
  // descriptor read that came back undefined here would throw during boot and take
  // EVERY operation down rather than the one read that wants it. Index loop, so no
  // page-owned iterator is read while the table is still being built.
  const getter = (protos, name) => {
    for (let i = 0; i < protos.length; i++) {
      const desc = w.Object.getOwnPropertyDescriptor(protos[i], name);
      if (desc && desc.get) return desc.get;
    }
    return null;
  };
  const mapProto = w.Map.prototype;
  // %MapIteratorPrototype%.next, reached without ever touching Symbol.iterator, so
  // walking our own table below needs no page-resolved iterator protocol.
  const itNext = w.Object.getPrototypeOf(mapProto.entries.call(new w.Map())).next;
  return {
    Map: w.Map,
    WeakMap: w.WeakMap,
    WeakRef: w.WeakRef,
    Set: w.Set,
    F: w.Function,
    // The page's own Function, for the function a CALLER hands to `evaluate`: it is
    // about the page's variables, which only code compiled in the page's global sees.
    // A read of ours is compiled by `F`, where the page has no say in what it answers.
    pageF: page.Function,
    // Whether this bundle has a world of its own, apart from the page's.
    ownWorld: page !== w,
    // Ours, so the arguments are read here and cross to the page 1 by 1: the page's
    // own `apply` would be handed an array of this world, which it may not open
    // ("Permission denied to access property length", measured).
    apply: w.Reflect.apply,
    // The engine's own view of an object of the page's, which is what tells a DOM
    // object from a plain one whatever the page did to its prototypes. Defined only
    // where this bundle has a world of its own, and read only there.
    xray: typeof XPCNativeWrapper === 'function' ? XPCNativeWrapper : null,
    isArray: w.Array.isArray,
    keys: w.Object.keys,
    isView: w.ArrayBuffer.isView,
    mapGet: mapProto.get,
    mapSet: mapProto.set,
    mapDel: mapProto.delete,
    mapEntries: mapProto.entries,
    itNext: itNext,
    wmGet: w.WeakMap.prototype.get,
    wmSet: w.WeakMap.prototype.set,
    deref: w.WeakRef.prototype.deref,
    connected: w.Object.getOwnPropertyDescriptor(w.Node.prototype, 'isConnected').get,
    qsa: Document.prototype.querySelectorAll,
    // The markup read (65_extract.js). These 7 were the last names in this bundle
    // resolved on the page's own prototypes at call time, and the cost was not a
    // count: with `NodeList.prototype.forEach` replaced by a no-op, the pass that
    // drops <script> elements from the clone visited nothing and the caller got back
    // the scripts it had asked to have removed. A wrong answer, silently.
    qs: Document.prototype.querySelector,
    docEl: getter([Document.prototype], 'documentElement'),
    clone: Node.prototype.cloneNode,
    drop: Element.prototype.remove,
    outer: getter([Element.prototype], 'outerHTML'),
    inner: getter([w.HTMLElement.prototype, Element.prototype], 'innerText'),
    text: getter([Node.prototype], 'textContent'),
    eqsa: Element.prototype.querySelectorAll,
    efp: Document.prototype.elementsFromPoint,
    gbcr: Element.prototype.getBoundingClientRect,
    matches: Element.prototype.matches,
    closest: Element.prototype.closest,
    rootOf: Node.prototype.getRootNode,
    into: Element.prototype.scrollIntoView,
    gcs: w.getComputedStyle.bind(w),
    atob: w.atob.bind(w),
    // Numeric helpers. The walk calls these once per element per snapshot, which is
    // the hottest path in the product and the one most worth counting from a page.
    toInt: w.parseInt,
    toFloat: w.parseFloat,
    min: w.Math.min,
    max: w.Math.max,
    // The evaluate envelope. `then` is taken off the prototype because that is where
    // a page would patch it; the promise we hand back is then chained by the driver's
    // own serializer, which is outside our realm and outside this boundary.
    presolve: w.Promise.resolve.bind(w.Promise),
    pthen: w.Promise.prototype.then,
    // An anchor already resolves its own href, so reading its `pathname` costs no URL
    // construction, no page-resolved constructor and no try/catch: an href the parser
    // rejects simply reports the empty string.
    apath: w.Object.getOwnPropertyDescriptor(w.HTMLAnchorElement.prototype, 'pathname').get,
  };
})();

// Every op is wrapped in this, so an op NEVER throws across the boundary. A bug in
// our own code then surfaces as a readable error instead of being misclassified as
// a dead execution context by the caller.
function guard(fn) {
  return (a) => {
    try {
      return fn(a);
    } catch (e) {
      return { err: 'internal', msg: String((e && e.message) || e) };
    }
  };
}

// Identity is the live element object: an element already known keeps its id even
// when everything around it moved. The counter never rewinds, so a retired number
// is never handed to a different element.
function mint(store, el) {
  const known = B.wmGet.call(store.byEl, el);
  if (known !== undefined) {
    const ref = B.mapGet.call(store.byId, known);
    if (!ref || B.deref.call(ref) !== el) {
      B.mapSet.call(store.byId, known, new B.WeakRef(el));
    }
    return known;
  }
  const id = 'e' + store.n++;
  B.mapSet.call(store.byId, id, new B.WeakRef(el));
  B.wmSet.call(store.byEl, el, id);
  return id;
}

function pick(store, id) {
  const ref = B.mapGet.call(store.byId, id);
  const el = ref && B.deref.call(ref);
  return el && B.connected.call(el) ? el : null;
}

// Bounds the string keys only. The refs are weak, so nothing is pinned either way.
// The walk uses the captured iterator and plain index writes, never `for...of` and
// never an array method, so replacing any of those on a prototype reveals nothing.
function sweep(store) {
  const dead = [];
  const entries = B.mapEntries.call(store.byId);
  for (let step = B.itNext.call(entries); !step.done; step = B.itNext.call(entries)) {
    const el = B.deref.call(step.value[1]);
    if (!el || !B.connected.call(el)) dead[dead.length] = step.value[0];
  }
  for (let i = 0; i < dead.length; i++) B.mapDel.call(store.byId, dead[i]);
}
