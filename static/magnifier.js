const toggle = document.getElementById("magnifierToggle");
const dashboard = document.querySelector("main.page");
const lens = document.querySelector(".dashboard-magnifier");
const shadow = lens.attachShadow({ mode: "open" });
const stylesheet = document.querySelector('link[href^="/static/app.css"]').cloneNode();
const zoom = 2;
const anchorSelector = ".panel, .standalone-app-header";
const scrollSelector = ".cosmic-scroll, .planting-scroll";

let enabled = false;
let position;
let animation;
let mirror;
let anchors;
let canvases;
let scrollAreas;
let dirty = true;
let styled = false;

const observer = new MutationObserver(refreshMirror);
const resizeObserver = new ResizeObserver(scheduleRender);

stylesheet.addEventListener("load", () => {
  styled = true;
  scheduleRender();
}, { once: true });
shadow.append(stylesheet);

function refreshMirror() {
  dirty = true;
  scheduleRender();
}

function scheduleRender() {
  if (enabled && animation === undefined) animation = requestAnimationFrame(render);
}

function pairElements(copy, selector) {
  const originals = dashboard.querySelectorAll(selector);
  return Array.from(copy.querySelectorAll(selector), (node, index) => [originals[index], node]);
}

function rebuildMirror() {
  const copy = dashboard.cloneNode(true);
  // Preserve Ponoma's body theme and direction selectors inside the shadow tree.
  const root = document.documentElement.cloneNode(false);
  const body = document.body.cloneNode(false);
  root.classList.add("magnifier-document");
  root.style.transform = `scale(${zoom})`;
  body.append(copy);
  root.append(body);

  anchors = new Map(pairElements(copy, anchorSelector));
  scrollAreas = pairElements(copy, scrollSelector);
  canvases = pairElements(copy, "canvas");

  mirror?.remove();
  mirror = root;
  shadow.append(mirror);
  dirty = false;
}

function render() {
  animation = undefined;
  if (!position) {
    lens.hidden = true;
    return;
  }

  lens.hidden = false;
  const viewportWidth = document.documentElement.clientWidth;
  const viewportHeight = window.innerHeight;
  const { clientWidth: width, clientHeight: height, offsetWidth, offsetHeight } = lens;
  const x = Math.max(0, Math.min(position.x, viewportWidth - 1));
  const y = Math.max(0, Math.min(position.y, viewportHeight - 1));
  let top = y - offsetHeight / 2;
  if (position.touch) top = y >= offsetHeight + 24 ? y - offsetHeight - 24 : y + 24;
  const left = Math.max(0, Math.min(x - offsetWidth / 2, viewportWidth - offsetWidth));
  top = Math.max(0, Math.min(top, viewportHeight - offsetHeight));
  lens.style.transform = `translate(${left}px, ${top}px)`;

  if (!styled || document.querySelector("dialog[open]") || document.body.classList.contains("scenery-mode")) return;
  if (dirty) rebuildMirror();
  mirror.style.width = `${document.body.clientWidth}px`;

  for (const [original, copy] of scrollAreas) {
    copy.scrollLeft = original.scrollLeft;
    copy.scrollTop = original.scrollTop;
  }

  const anchor = document.elementFromPoint(x, y)?.closest(anchorSelector);
  const mirroredAnchor = anchors.get(anchor);
  const mirrorBounds = mirror.getBoundingClientRect();
  const sourceBox = (mirroredAnchor ? anchor : document.body).getBoundingClientRect();
  const copyBox = mirroredAnchor ? mirroredAnchor.getBoundingClientRect() : mirrorBounds;
  const sampleX = copyBox.left + (x - sourceBox.left) * zoom;
  const sampleY = copyBox.top + (y - sourceBox.top) * zoom;
  const halfWidth = width / 2;
  const halfHeight = height / 2;

  // Cloning a canvas copies its dimensions. Copy its rendered pixels when in view.
  for (const [original, copy] of canvases) {
    const rect = copy.getBoundingClientRect();
    if (!rect.width || !rect.height || !original.width || !original.height ||
        rect.right < sampleX - halfWidth || rect.left > sampleX + halfWidth ||
        rect.bottom < sampleY - halfHeight || rect.top > sampleY + halfHeight) continue;
    if (copy.width !== original.width) copy.width = original.width;
    if (copy.height !== original.height) copy.height = original.height;
    const context = copy.getContext("2d");
    context.clearRect(0, 0, copy.width, copy.height);
    context.drawImage(original, 0, 0);
  }

  mirror.style.transform = `translate(${halfWidth - (sampleX - mirrorBounds.left)}px, ${halfHeight - (sampleY - mirrorBounds.top)}px) scale(${zoom})`;
}

function setEnabled(value) {
  enabled = value;
  toggle.setAttribute("aria-pressed", String(enabled));
  if (enabled) {
    position = { x: document.documentElement.clientWidth / 2, y: window.innerHeight / 2 };
    observer.observe(dashboard, { subtree: true, attributes: true, childList: true, characterData: true });
    observer.observe(document.body, { attributes: true, attributeFilter: ["class", "style"] });
    for (const dialog of document.querySelectorAll("dialog")) {
      observer.observe(dialog, { attributes: true, attributeFilter: ["open"] });
    }
    resizeObserver.observe(dashboard);
    scheduleRender();
    return;
  }

  observer.disconnect();
  resizeObserver.disconnect();
  cancelAnimationFrame(animation);
  animation = undefined;
  lens.hidden = true;
  mirror?.remove();
  mirror = anchors = canvases = scrollAreas = undefined;
  dirty = true;
}

toggle.addEventListener("click", () => setEnabled(!enabled));
document.addEventListener("keydown", (event) => {
  if (enabled && event.key === "Escape" && !document.querySelector("dialog[open]")) setEnabled(false);
});

window.addEventListener("pointermove", (event) => {
  if (!enabled || event.pointerType === "touch") return;
  position = { x: event.clientX, y: event.clientY };
  scheduleRender();
}, { passive: true });

window.addEventListener("scroll", scheduleRender, { capture: true, passive: true });
window.addEventListener("resize", scheduleRender);
dashboard.addEventListener("input", refreshMirror);
dashboard.addEventListener("dashboard-graphics-redrawn", scheduleRender);

function trackTouch(event) {
  if (!enabled) return;
  const finger = event.touches[0];
  position = event.touches.length === 1 ? { x: finger.clientX, y: finger.clientY, touch: true } : undefined;
  scheduleRender();
}

// Keep tracking the finger while the browser handles the scroll and momentum.
window.addEventListener("touchstart", trackTouch, { passive: true });
window.addEventListener("touchmove", trackTouch, { passive: true });
