"use strict";

const $ = (id) => document.getElementById(id);
const token = document.querySelector("meta[name=token]").content;
const welcome = $("welcome");
const approvals = new Map();
let chat = -1;      // which conversation this page is showing
let seen = 0;       // how many of its events we've drawn
let busy = false;
let reply = null;   // the reply currently being written: { box, text }
let thought = null; // the thinking currently being written

// "light", "dark", or "" to match the computer. style.css does the rest.
function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
}
setTheme(localStorage.getItem("theme") || "");

async function api(name, data = {}) {
  const response = await fetch("/api/" + name, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Token": token },
    body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error), { status: response.status });
  return result;
}

function make(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function button(label, action, className = "") {
  const element = make("button", className, label);
  element.type = "button";
  element.onclick = action;
  return element;
}

// Make invisible characters visible, so a command can't look different from what it is.
function reveal(text) {
  return text.replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]/g,
    (c) => `[U+${c.charCodeAt(0).toString(16).toUpperCase().padStart(4, "0")}]`);
}

/* ---- Markdown. Builds elements from text and never inserts HTML from the AI. ---- */

function inline(parent, text) {
  const pattern = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(text.slice(last, match.index));
    if (match[1]) {
      parent.append(make("code", "", match[1].slice(1, -1)));
    } else if (match[2]) {
      inline(parent.appendChild(make("strong")), match[2].slice(2, -2));
    } else {
      const link = make("a", "", match[3]);
      link.href = link.title = match[4];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      parent.append(link);
    }
    last = match.index + match[0].length;
  }
  parent.append(text.slice(last));
}

function codeBlock(language, code) {
  const block = make("div", "block");
  const bar = block.appendChild(make("div", "block-bar"));
  bar.append(make("span", "", language || "text"));
  const copy = button("Copy", async () => {
    await navigator.clipboard.writeText(code);
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy"; }, 1500);
  });
  bar.append(copy);
  block.appendChild(make("pre")).append(make("code", "", code));
  return block;
}

function renderMarkdown(box, text) {
  const parts = [];
  const lines = text.split("\n");
  let paragraph = null;
  let list = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^\s*(`{3,})\s*([^`\s]*)/);
    const item = line.match(/^\s*(?:[-*]|(\d+)[.)])\s+(.*)/);
    const heading = line.match(/^#{1,6}\s+(.*)/);
    if (fence) {
      const code = [];
      while (++i < lines.length && !(lines[i].trim().startsWith(fence[1]) && /^`+$/.test(lines[i].trim()))) {
        code.push(lines[i]);
      }
      parts.push(codeBlock(fence[2], code.join("\n")));
      paragraph = list = null;
    } else if (heading) {
      inline(parts[parts.push(make("h3")) - 1], heading[1]);
      paragraph = list = null;
    } else if (item) {
      const tag = item[1] ? "OL" : "UL";
      if (!list || list.tagName !== tag) {
        list = make(tag);
        if (item[1]) list.start = Number(item[1]);
        parts.push(list);
      }
      inline(list.appendChild(make("li")), item[2]);
      paragraph = null;
    } else if (!line.trim()) {
      paragraph = null;
    } else {
      list = null;
      if (paragraph) paragraph.append(document.createElement("br"));
      else parts.push(paragraph = make("p"));
      inline(paragraph, line);
    }
  }
  box.replaceChildren(...parts);
}

/* ---- Drawing what the agent does ---- */

function diffView(text, kind) {
  const pre = make("pre");
  const isDiff = kind === "edit" || kind === "private";
  for (const line of reveal(text).split("\n")) {
    let type = "";
    if (isDiff && !/^(---|\+\+\+) (before|after)$/.test(line)) {
      type = { "+": "add", "-": "remove", "@": "place" }[line[0]] || "";
    } else if (isDiff) {
      continue;
    }
    if (kind === "command") pre.append(line + "\n");
    else pre.append(make("span", "line " + type, line));
  }
  return pre;
}

function approvalCard(event) {
  const card = make("section", "approval " + event.kind);
  const title = card.appendChild(make("h3", "", reveal(event.title) + "?"));
  card.append(diffView(event.detail, event.kind));
  const actions = card.appendChild(make("div", "actions"));
  const answer = async (allowed, allowEdits = false) => {
    actions.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try {
      await api("answer", { id: event.id, allowed, allow_edits: allowEdits });
    } catch (error) {
      note(error.message, "problem");
    }
  };
  actions.append(button("Allow", () => answer(true), "primary"), button("Don't allow", () => answer(false)));
  if (event.kind === "edit") {
    actions.append(button("Allow all file edits in this chat", () => answer(true, true)));
  }
  approvals.set(event.id, { card, title, actions });
  return card;
}

function folded(label, content) {
  const box = make("details");
  box.append(make("summary", "", label), content);
  return box;
}

function note(text, className = "") {
  $("log").append(make("p", "note " + className, text));
}

const TOOL_NAMES = {
  list_files: "Looking at files", read_file: "Reading", search_files: "Searching files for",
  write_file: "Writing", edit_file: "Editing", delete_file: "Deleting", run_command: "Running a command",
};

// The panel under "Working": what the agent is doing and thinking, for the latest message.
function drawActivity(event) {
  const panel = $("activity-log");
  const atBottom = panel.scrollHeight - panel.scrollTop - panel.clientHeight < 40;
  if (event.type === "user") {
    panel.replaceChildren();
    thought = null;
  } else if (event.type === "thinking_delta") {
    if (!thought) {
      const box = panel.appendChild(make("div", "thought"));
      box.append(make("b", "", "Thinking"));
      thought = box.appendChild(make("div"));
    }
    thought.append(reveal(event.text));
  } else if (event.type !== "usage") {
    thought = null;
    if (event.type === "tool") panel.append(toolStep(event));
    if (event.type === "tool_error") panel.append(make("div", "step problem", event.text));
    if (event.type === "text") panel.append(make("div", "step", "Writing the reply"));
  }
  $("activity").hidden = !panel.childNodes.length;
  if (atBottom) panel.scrollTop = panel.scrollHeight;
}

function toolStep(event) {
  const step = make("div", "step");
  step.append(make("b", "", TOOL_NAMES[event.name] || "Using a tool"), " " + reveal(event.detail));
  return step;
}

function draw(event) {
  drawActivity(event);
  const log = $("log");
  welcome.remove();
  if (event.type !== "delta" && event.type !== "usage") reply = null;
  switch (event.type) {
    case "user":
      log.append(make("div", "user", event.text));
      busy = true;
      break;
    case "text":
      reply = { box: log.appendChild(make("div", "reply")), text: "" };
      break;
    case "delta":
      if (!reply) reply = { box: log.appendChild(make("div", "reply")), text: "" };
      reply.text += event.text;
      return reply;
    case "tool":
      log.append(toolStep(event));
      break;
    case "tool_error":
      log.append(make("div", "step problem", event.text));
      break;
    case "approval":
      log.append(approvalCard(event));
      break;
    case "approval_done": {
      const { card, title, actions } = approvals.get(event.id);
      card.classList.add("finished");
      title.textContent = title.textContent.slice(0, -1) + (event.allowed ? ": allowed" : ": not allowed");
      actions.remove();
      break;
    }
    case "auto":
      log.append(folded(event.title + " (allowed for this chat)", diffView(event.detail, "edit")));
      break;
    case "output":
      log.append(folded("Command output", make("pre", "", event.text)));
      break;
    case "usage":
      $("usage").textContent = `Memory ${Math.min(100, Math.round(100 * event.used / event.limit))}% full`;
      break;
    case "error":
      note(event.text, "problem");
      break;
    case "info":
      note(event.text);
      break;
    case "done":
      busy = false;
      break;
  }
  return null;
}

function resetPage() {
  $("log").replaceChildren(welcome);
  $("usage").textContent = "";
  $("activity-log").replaceChildren();
  $("activity").hidden = true;
  approvals.clear();
  seen = 0;
  busy = false;
  reply = thought = null;
}

function showState() {
  const waiting = [...approvals.values()].some(({ card }) => !card.classList.contains("finished"));
  $("status").hidden = !busy;
  $("status").textContent = waiting ? "Waiting for your answer…" : "Working…";
  $("send").hidden = busy;
  $("stop").hidden = !busy;
}

async function listen() {
  let offline = false;
  for (;;) {
    try {
      const update = await api("events", { chat, after: seen });
      if (offline) return location.reload();
      const scroll = $("scroll");
      const atBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
      if (update.chat !== chat) resetPage();
      chat = update.chat;
      seen = update.next;
      $("project").textContent = update.project;
      const changed = new Set(update.events.map(draw).filter(Boolean));
      changed.forEach(({ box, text }) => renderMarkdown(box, text));
      showState();
      if (atBottom && update.events.length) scroll.scrollTop = scroll.scrollHeight;
    } catch (error) {
      if (error.status === 403) return location.reload();  // the agent was restarted
      if (!offline) note("Lost contact with the agent. If you closed its window, start it again.", "problem");
      offline = true;
      await new Promise((done) => setTimeout(done, 2000));
    }
  }
}

/* ---- Buttons and typing ---- */

function fitInput() {
  $("input").style.height = "auto";
  $("input").style.height = $("input").scrollHeight + 2 + "px";
}

async function attempt(action) {
  try {
    await action();
  } catch (error) {
    note(error.message, "problem");
    $("scroll").scrollTop = $("scroll").scrollHeight;
  }
}

$("composer").onsubmit = (event) => {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text || busy) return;
  attempt(async () => {
    await api("send", { text });
    $("input").value = "";
    fitInput();
    $("scroll").scrollTop = $("scroll").scrollHeight;
  });
};
$("input").oninput = fitInput;
$("input").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
};
if (localStorage.getItem("activity") === "open") $("activity").open = true;
$("activity").ontoggle = () => {
  localStorage.setItem("activity", $("activity").open ? "open" : "closed");
  $("activity-log").scrollTop = $("activity-log").scrollHeight;
};
$("stop").onclick = () => attempt(() => api("stop"));
$("new-chat").onclick = () => attempt(() => api("new"));
welcome.querySelectorAll("button").forEach((idea) => {
  idea.onclick = () => { $("input").value = idea.textContent; fitInput(); $("input").focus(); };
});

$("settings").onclick = $("project").onclick = () => {
  $("folder").value = $("project").textContent;
  $("theme").value = document.documentElement.dataset.theme;
  $("settings-error").textContent = "";
  $("dialog").showModal();
};
$("cancel").onclick = () => $("dialog").close();
$("settings-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const folder = $("folder").value.trim();
    if (folder !== $("project").textContent) await api("new", { project: folder });
    setTheme($("theme").value);
    $("dialog").close();
  } catch (error) {
    $("settings-error").textContent = error.message;
  }
};

listen();
$("input").focus();
