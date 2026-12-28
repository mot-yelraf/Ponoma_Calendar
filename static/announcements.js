import { clock, t } from "./localization.js";

const voiceForm = document.getElementById("voiceForm");
const displayLanguage = voiceForm.elements.language_mode;
const voiceType = voiceForm.elements.voice;
const speechChoice = voiceForm.elements.speech_choice;
const previewButton = document.getElementById("previewVoice");
const status = document.getElementById("status");
const rulesForm = document.getElementById("announcementsForm");
const ruleList = document.getElementById("announcementList");
const template = document.getElementById("announcementTemplate");
const addButton = document.getElementById("addAnnouncement");
const selectedDateCheckbox = document.getElementById("selectedDateAnnouncementEnabled");
const playButton = document.getElementById("playAnnouncements");
let previewContext;
let previewSource;

function voiceSettings() {
  return {
    language_mode: displayLanguage.value,
    voice: voiceType.value,
    speech_choice: speechChoice.value,
  };
}

function jsonRequest(method, data) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
}

function updateVoiceOptions() {
  const key = `${displayLanguage.value}-${voiceType.value}`;
  const isAvailable = (keys) => keys.split(" ").includes(key);
  for (const option of speechChoice.options) {
    const automatic = option.value === "display";
    const say = isAvailable(option.dataset.say);
    const espeak = isAvailable(option.dataset.espeak);
    option.hidden = !automatic && !say && !espeak;
    option.disabled = option.hidden;
    option.classList.toggle("macos-say-available", say);
    const engine = say ? speechChoice.dataset.sayLabel : espeak && !automatic ? speechChoice.dataset.espeakLabel : "";
    option.textContent = engine ? `${option.dataset.label} · ${engine}` : option.dataset.label;
  }
  if (speechChoice.selectedOptions[0]?.disabled) speechChoice.value = "display";
  speechChoice.classList.toggle("macos-say-available",
    speechChoice.selectedOptions[0]?.classList.contains("macos-say-available"));
}

voiceForm.addEventListener("change", updateVoiceOptions);
updateVoiceOptions();

voiceForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = voiceForm.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const response = await fetch("/api/language", jsonRequest("POST", voiceSettings()));
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error("Language and voice save failed");
    voiceType.dataset.saved = payload.voice;
    for (const option of voiceType.options) option.defaultSelected = option.value === payload.voice;
    for (const option of speechChoice.options) option.defaultSelected = option.value === payload.speech_choice;
    document.getElementById("pausedVoiceNotice")?.remove();
    if (payload.language_mode !== voiceForm.dataset.languageMode) {
      window.location.reload();
      return;
    }
    status.textContent = t("Language and voice saved.");
  } catch (error) {
    status.textContent = t("Failed to save language and voice.");
  } finally {
    button.disabled = false;
  }
});

previewButton.addEventListener("click", async () => {
  previewButton.disabled = true;
  previewSource?.stop();
  status.textContent = t("Preparing voice preview.");
  try {
    const desktop = window.pywebview && ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);
    if (!desktop) {
      // Resume audio while the click is still a user gesture, before synthesis starts.
      previewContext ??= new AudioContext();
      await previewContext.resume();
    }
    const path = desktop ? "/api/announcements/preview?play_locally=true" : "/api/announcements/preview";
    const response = await fetch(path, jsonRequest("POST", voiceSettings()));
    if (!response.ok) throw new Error("Voice preview failed");
    if (desktop) {
      status.textContent = t("Voice preview finished.");
      return;
    }
    const buffer = await previewContext.decodeAudioData(await response.arrayBuffer());
    const source = previewContext.createBufferSource();
    source.buffer = buffer;
    source.connect(previewContext.destination);
    source.start();
    previewSource = source;
    source.onended = () => {
      if (previewSource === source) previewSource = undefined;
      source.disconnect();
    };
    status.textContent = t("Playing voice preview.");
  } catch (error) {
    status.textContent = t("Voice unavailable. Check the speech settings on the calendar host.");
  } finally {
    previewButton.disabled = false;
  }
});

function updateAddButton() {
  addButton.disabled = ruleList.children.length >= Number(rulesForm.dataset.limit);
}

function appendRule(rule, expanded = false) {
  const card = template.content.firstElementChild.cloneNode(true);
  if (rule.id) card.dataset.id = rule.id;
  const name = card.querySelector('[name="name"]');
  const schedule = card.querySelector('[name="schedule"]');
  const time = card.querySelector('[name="time"]');
  const fields = card.querySelector(".announcement-fields");
  const toggle = card.querySelector(".announcement-toggle");
  name.value = rule.name;
  schedule.value = rule.schedule ?? "time";
  time.value = rule.time ?? "";
  card.querySelector('[name="enabled"]').checked = rule.enabled;
  for (const input of card.querySelectorAll('[name="weekdays"]')) {
    input.checked = rule.weekdays.includes(Number(input.value));
  }
  for (const input of card.querySelectorAll('[name="actions"]')) {
    input.checked = rule.actions.includes(input.value);
  }

  function updateTitle() {
    card.querySelector("[data-announcement-name]").textContent = name.value.trim() || t("New Announcement");
    card.querySelector("[data-announcement-time]").textContent = schedule.value === "time"
      ? (time.value ? clock(time.value) : "")
      : schedule.selectedOptions[0].textContent;
  }
  function updateSchedule() {
    const fixedTime = schedule.value === "time";
    time.closest("label").hidden = !fixedTime;
    time.disabled = !fixedTime;
    updateTitle();
  }
  function expand(open) {
    fields.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  }
  name.addEventListener("input", updateTitle);
  schedule.addEventListener("change", updateSchedule);
  time.addEventListener("input", updateTitle);
  card.addEventListener("invalid", () => expand(true), true);
  toggle.addEventListener("click", () => expand(fields.hidden));
  card.querySelector(".announcement-remove").addEventListener("click", () => {
    card.remove();
    updateAddButton();
    addButton.focus();
  });
  updateSchedule();
  expand(expanded);
  ruleList.append(card);
  if (expanded) name.focus();
}

function readRule(card) {
  return {
    ...(card.dataset.id ? { id: card.dataset.id } : {}),
    name: card.querySelector('[name="name"]').value.trim(),
    schedule: card.querySelector('[name="schedule"]').value,
    time: card.querySelector('[name="time"]').value || null,
    enabled: card.querySelector('[name="enabled"]').checked,
    weekdays: Array.from(card.querySelectorAll('[name="weekdays"]:checked'), (input) => Number(input.value)),
    actions: Array.from(card.querySelectorAll('[name="actions"]:checked'), (input) => input.value),
  };
}

function updatePlayButton() {
  const hasEnabledAnnouncements = savedAnnouncements.some((rule) => rule.enabled);
  playButton.disabled = !hasEnabledAnnouncements || playbackRequested;
  playButton.title = t(hasEnabledAnnouncements ? "Play all enabled announcements" : "No enabled announcements.");
}

let savedAnnouncements = JSON.parse(document.getElementById("announcements-data").textContent);
let selectedDateEnabled = selectedDateCheckbox.defaultChecked;
let playbackRequested = false;
updatePlayButton();
savedAnnouncements.forEach((rule) => appendRule(rule));
updateAddButton();

addButton.addEventListener("click", () => {
  appendRule({
    name: "", time: "07:00", enabled: false, weekdays: [0, 1, 2, 3, 4, 5, 6], actions: [],
  }, true);
  updateAddButton();
});

rulesForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const cards = Array.from(ruleList.children);
  const announcements = cards.map(readRule);
  const selected_date_enabled = selectedDateCheckbox.checked;
  const invalid = announcements.findIndex((rule) => !rule.name || !rule.weekdays.length || !rule.actions.length);
  if (invalid !== -1) {
    const toggle = cards[invalid].querySelector(".announcement-toggle");
    if (toggle.getAttribute("aria-expanded") === "false") toggle.click();
    toggle.focus();
    status.textContent = t("Give each announcement a name and choose at least one day and one item to announce.");
    return;
  }
  // Freeze the submitted draft until saved IDs can be applied to the same cards.
  const controls = Array.from(rulesForm.querySelectorAll("button, input, select")).filter((control) => !control.disabled);
  controls.forEach((control) => { control.disabled = true; });
  try {
    const response = await fetch("/api/announcements", jsonRequest("PUT", { announcements, selected_date_enabled }));
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error("Announcement save failed");
    savedAnnouncements = payload.announcements;
    selectedDateEnabled = payload.selected_date_enabled;
    selectedDateCheckbox.checked = selectedDateEnabled;
    savedAnnouncements.forEach((rule, index) => {
      cards[index].dataset.id = rule.id;
      cards[index].querySelector('[name="enabled"]').checked = rule.enabled;
    });
    updatePlayButton();
    status.textContent = t("Announcements saved.");
  } catch (error) {
    status.textContent = t("Failed to save announcements.");
  } finally {
    controls.forEach((control) => { control.disabled = false; });
    updateAddButton();
  }
});

document.addEventListener("calendar-date-selected", (event) => {
  if (!selectedDateEnabled || voiceType.dataset.saved === "none") return;
  void fetch("/api/announcements/selected-date", jsonRequest("POST", { day: event.detail })).catch(() => {});
});

playButton.addEventListener("click", async () => {
  const announcementsAtRequest = savedAnnouncements;
  playbackRequested = true;
  updatePlayButton();
  try {
    const response = await fetch("/api/announcements/play", jsonRequest("POST", {}));
    if (response.status === 422 && savedAnnouncements === announcementsAtRequest) {
      const payload = await response.json();
      if (payload.error === "no_enabled_announcements") savedAnnouncements = [];
    }
  } catch {
    return;
  } finally {
    playbackRequested = false;
    updatePlayButton();
  }
});
