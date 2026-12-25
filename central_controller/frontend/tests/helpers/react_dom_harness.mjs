import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "../..");
const require = createRequire(path.join(frontendRoot, "package.json"));

const esbuild = require("esbuild");

export function installDomShim() {
  class Element {
    get textContent() {
      if (this.children.length === 0 && this._textContent !== undefined) return this._textContent;
      return this.children.map((c) => (c.nodeType === 3 ? c.nodeValue : c.textContent)).join("");
    }
    set textContent(v) {
      this._textContent = String(v ?? "");
      this.children = [makeText(v)];
    }
    get options() {
      return findAllNodes(this, (n) => n.tagName === "OPTION");
    }
  }
  class HTMLIFrameElement extends Element {}
  class HTMLElement extends Element {}
  class SVGElement extends Element {}

  const listeners = new Map();
  const storage = new Map();

  function makeText(val) {
    return { nodeType: 3, nodeValue: String(val ?? ""), parentNode: null, ownerDocument: doc };
  }

  function makeNode(tag) {
    const n = new HTMLElement();
    n._textContent = undefined;
    return Object.assign(n, {
      tagName: String(tag).toUpperCase(),
      nodeType: 1,
      style: {},
      children: [],
      attributes: {},
      className: "",
      value: "",
      checked: false,
      disabled: false,
      parentNode: null,
      ownerDocument: doc,
      setAttribute(k, v) {
        this.attributes[k] = String(v);
        if (k === "class") this.className = String(v);
      },
      removeAttribute(k) {
        delete this.attributes[k];
      },
      getAttribute(k) {
        return k in this.attributes ? this.attributes[k] : null;
      },
      addEventListener(type, fn) {
        if (!this._listeners) this._listeners = new Map();
        if (!this._listeners.has(type)) this._listeners.set(type, new Set());
        this._listeners.get(type).add(fn);
      },
      removeEventListener(type, fn) {
        this._listeners?.get(type)?.delete(fn);
      },
      dispatchEvent(evt) {
        const set = this._listeners?.get(evt.type);
        if (set) {
          for (const fn of set) fn(evt);
        }
        return true;
      },
      appendChild(c) {
        c.parentNode = this;
        this.children.push(c);
        return c;
      },
      insertBefore(c, ref) {
        c.parentNode = this;
        const idx = this.children.indexOf(ref);
        if (idx >= 0) this.children.splice(idx, 0, c);
        else this.children.push(c);
        return c;
      },
      removeChild(c) {
        const idx = this.children.indexOf(c);
        if (idx >= 0) this.children.splice(idx, 1);
        c.parentNode = null;
        return c;
      },
      contains(target) {
        if (target === this) return true;
        return this.children.some((c) => c === target || (typeof c.contains === "function" && c.contains(target)));
      },
      focus() {
        doc.activeElement = this;
      },
      querySelectorAll(selector) {
        const tag = String(selector || "").toUpperCase();
        return findAllNodes(this, (n) => n.tagName === tag);
      },
      getBoundingClientRect() {
        return { left: 0, top: 0, width: 640, height: 360, right: 640, bottom: 360 };
      },
      getContext() {
        return {
          clearRect() {},
          fillRect() {},
          strokeRect() {},
          beginPath() {},
          closePath() {},
          moveTo() {},
          lineTo() {},
          arc() {},
          fill() {},
          stroke() {},
          fillText() {},
          save() {},
          restore() {},
          setLineDash() {},
          createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
          putImageData() {},
        };
      },
    });
  }

  const doc = {
    nodeType: 9,
    documentElement: null,
    body: null,
    activeElement: null,
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    createElement: (t) => makeNode(t),
    createElementNS: (_ns, t) => makeNode(t),
    createTextNode: (v) => makeText(v),
    createComment: () => ({ nodeType: 8, parentNode: null, ownerDocument: doc }),
    createDocumentFragment: () => makeNode("#fragment"),
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  doc.documentElement = makeNode("HTML");
  doc.body = makeNode("BODY");

  globalThis.Element = Element;
  globalThis.HTMLElement = HTMLElement;
  globalThis.SVGElement = SVGElement;
  globalThis.HTMLIFrameElement = HTMLIFrameElement;
  globalThis.Node = Element;
  globalThis.window = globalThis;
  globalThis.location = globalThis.location || { protocol: "http:", host: "localhost:5173" };
  globalThis.document = doc;
  if (!globalThis.navigator) {
    Object.defineProperty(globalThis, "navigator", { value: { userAgent: "node" }, configurable: true });
  }
  globalThis.localStorage = {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
    clear: () => storage.clear(),
  };
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) {
      this.type = type;
      this.detail = init.detail;
    }
  };
  globalThis.URL = globalThis.URL || URL;
  if (!globalThis.URL.createObjectURL) globalThis.URL.createObjectURL = () => "blob:mock";
  if (!globalThis.URL.revokeObjectURL) globalThis.URL.revokeObjectURL = () => {};

  const winListeners = new Map();
  globalThis.addEventListener = (type, fn) => {
    if (!winListeners.has(type)) winListeners.set(type, new Set());
    winListeners.get(type).add(fn);
  };
  globalThis.removeEventListener = (type, fn) => {
    winListeners.get(type)?.delete(fn);
  };
  globalThis.dispatchEvent = (evt) => {
    const set = winListeners.get(evt.type);
    if (set) for (const fn of set) fn(evt);
    return true;
  };

  const React = require("react");
  const ReactDOM = require("react-dom");
  const { createRoot } = require("react-dom/client");
  return { React, ReactDOM, createRoot, doc, makeNode };
}

export async function loadFrontendModule(relPath) {
  const absEntry = path.resolve(frontendRoot, relPath);
  const out = await esbuild.build({
    entryPoints: [absEntry],
    bundle: true,
    write: false,
    format: "cjs",
    platform: "node",
    jsx: "automatic",
    external: ["react", "react-dom", "react-dom/client", "react/jsx-runtime", "lucide-react"],
  });
  const code = out.outputFiles[0].text;
  const mod = { exports: {} };
  const localReq = createRequire(absEntry);
  const fn = new Function("require", "module", "exports", "__dirname", "__filename", code);
  fn(localReq, mod, mod.exports, path.dirname(absEntry), absEntry);
  return mod.exports;
}

export function findAllNodes(root, predicate) {
  const found = [];
  function walk(node) {
    if (!node || typeof node !== "object") return;
    if (predicate(node)) found.push(node);
    if (Array.isArray(node.children)) {
      for (const ch of node.children) walk(ch);
    }
  }
  walk(root);
  return found;
}
