// Runs in the browser. It talks to the backend and updates the page.
const $ = (id) => document.getElementById(id);
const messages = $("messages");
const question = $("question");
const send = $("send");

let documents = [];
let current = localStorage.getItem("chat") || "all";  // the open chat
const excluded = new Set();  // documents switched off in the "All documents" chat
let stopper = null;          // set while an answer is being written
let demo = false;            // true on the public demo

// Questions the sample documents can answer.
const SAMPLES = [
  ["file", "violet", "How much is the yearly gym plan?"],
  ["file", "pink", "What is the late fine at the library?"],
  ["file", "green", "What does error E07 mean on the solar inverter?"],
];

// textContent (not innerHTML) keeps text from files from running as code.
function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className || "";
  if (text !== undefined) node.textContent = text;
  return node;
}

// One of the line drawings defined at the top of index.html.
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "ic");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}

function tile(name, color) {
  const box = element("span", "tile " + color);
  box.append(icon(name));
  return box;
}

async function request(url, options) {
  const response = await fetch(url, options).catch((error) => {
    if (error.name === "AbortError") throw error;
    throw new Error("Cannot reach the app. Is run.bat still running?");
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "Something went wrong.");
  }
  return response;
}
const api = async (url, options) => (await request(url, options)).json();

function scrollDown() {
  messages.scrollTop = messages.scrollHeight;
}

// ---------- Sidebar ----------

async function loadDocuments() {
  documents = await api("/documents");
  if (current !== "all" && !documents.some((d) => d.id === current)) current = "all";
  drawSidebar();
}

// An icon and a colour for each kind of file.
function fileStyle(name) {
  if (/\.(png|jpe?g|webp|bmp)$/i.test(name)) return ["image", "pink"];
  if (/\.pdf$/i.test(name)) return ["file", "red"];
  if (/\.docx$/i.test(name)) return ["file", "blue"];
  return ["file", "green"];
}

function drawSidebar() {
  const chats = [{ id: "all", name: "All documents", icon: "stack", color: "amber" }];
  for (const doc of documents) {
    const [icon, color] = fileStyle(doc.name);
    chats.push({ ...doc, icon, color });
  }

  const makeItem = (chat) => {
    const item = element("li", chat.id === current ? "active" : "");
    item.title = chat.name;
    item.append(tile(chat.icon, chat.color), element("span", "name", chat.name));
    item.onclick = () => openChat(chat.id);
    if (chat.id !== "all") {
      const view = element("button", "view");
      view.append(icon("eye"));
      view.title = "Open document";
      view.onclick = (event) => {
        event.stopPropagation();
        openViewer(chat.id);
      };
      item.append(view);
    }
    if (chat.id !== "all" && chat.mine) {
      const remove = element("button", "remove");
      remove.append(icon("trash"));
      remove.title = "Delete document and its chat";
      remove.onclick = async (event) => {
        event.stopPropagation();  // do not also open the chat
        if (stopper || !confirm("Delete " + chat.name + " and its chat?")) return;
        try {
          await api("/documents/" + chat.id, { method: "DELETE" });
          await loadDocuments();
          await openChat(current);
        } catch (error) {
          $("status").textContent = error.message;
        }
      };
      item.append(remove);
    }
    return item;
  };

  if (!demo) return $("chats").replaceChildren(...chats.map(makeItem));
  // On the public demo, keep the visitor's files apart from the samples.
  const [all, ...files] = chats;
  const mine = files.filter((file) => file.mine).map(makeItem);
  $("chats").replaceChildren(
    makeItem(all),
    element("li", "heading", "Your documents"),
    ...(mine.length ? mine : [element("li", "empty", "Nothing uploaded yet")]),
    element("li", "heading", "Sample documents"),
    ...files.filter((file) => !file.mine).map(makeItem),
  );
}

// ---------- Chat area ----------

async function openChat(id, history) {
  if (stopper) {
    $("status").textContent = "Wait for the answer, or press ■ to stop it.";
    return;
  }
  current = id;
  localStorage.setItem("chat", id);
  $("status").textContent = "";
  $("sidebar").classList.remove("open");
  drawSidebar();
  drawHeader();

  history = await (history || api("/chats/" + id + "/messages"));
  if (id !== current) return;  // another chat was opened meanwhile
  messages.replaceChildren();
  if (!history.length) return showWelcome();
  for (const message of history) {
    if (message.role === "user") addUser(message.text);
    else finishBot(addBot(), message.text);
  }
  scrollDown();
}

function drawHeader() {
  const doc = documents.find((d) => d.id === current);
  $("title").textContent = doc ? doc.name : "All documents";
  $("open-doc").hidden = !doc;
  const on = documents.length - documents.filter((d) => excluded.has(d.id)).length;
  $("subtitle").textContent = doc
    ? "This chat searches only this document"
    : "Searching " + on + " of " + documents.length + " documents";

  // In the shared chat, each document can be switched on or off.
  $("chips").replaceChildren(...(doc ? [] : documents.map((d) => {
    const chip = element("button", "chip" + (excluded.has(d.id) ? "" : " on"), d.name);
    chip.onclick = () => {
      excluded.has(d.id) ? excluded.delete(d.id) : excluded.add(d.id);
      drawHeader();
    };
    return chip;
  })));
}

function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning!" : hour < 17 ? "Good afternoon!" : "Good evening!";
}

function showWelcome() {
  const box = element("div", "welcome");
  const suggestions = element("div", "suggestions");
  const card = (name, color, text, action) => {
    const button = element("button");
    button.append(tile(name, color), element("span", "", text));
    button.onclick = action;
    suggestions.append(button);
  };
  if (demo && current === "all" && !documents.some((d) => d.mine)) {
    for (const [icon, color, text] of SAMPLES) card(icon, color, text, () => ask(text));
  } else if (documents.length) {
    card("file", "violet", "Summarise this document", () => ask("Summarise this document"));
    card("search", "pink", "What are the key points?", () => ask("What are the key points?"));
    card("stack", "green", "List the important steps", () => ask("List the important steps"));
  } else {
    card("image", "pink", "Add an image", () => $("image-input").click());
    card("file", "blue", "Add a document", () => $("doc-input").click());
  }
  box.append(
    element("div", "scribble", greeting()),
    element("h1", "", documents.length ? "What shall we look up?" : "Add something to read"),
    element("p", "", documents.length ? "Try one of these, or ask in your own words." : "Each document gets its own chat."),
    suggestions,
  );
  messages.replaceChildren(box);
}

function addUser(text) {
  const row = element("div", "row user");
  const body = element("div", "body");
  body.append(element("div", "text", text));
  row.append(body);
  messages.append(row);
}

function addBot() {
  const row = element("div", "row bot");
  const body = element("div", "body");
  const text = element("div", "text");
  const dots = element("span", "dots");
  dots.append(element("span"), element("span"), element("span"));
  text.append(element("span", "thinking", "Flipping through your pages"), dots);
  body.append(text);
  const avatar = element("div", "avatar");
  avatar.append(icon("logo"));
  row.append(avatar, body);
  messages.append(row);
  return { row, body, text };
}

// Shows **bold** words as bold, without using innerHTML.
function setText(node, text) {
  node.replaceChildren(...text.split("**").map((part, i) =>
    i % 2 ? element("strong", "", part) : document.createTextNode(part)));
}

function finishBot(bot, answer) {
  setText(bot.text, answer);
}

// ---------- Document viewer ----------

const viewer = $("viewer");
let opened = null;  // the document on screen
let match = 0;      // which search result is selected

async function openViewer(id) {
  try {
    opened = { id, ...(await api("/documents/" + id + "/content")) };
  } catch (error) {
    $("status").textContent = error.message;
    return;
  }
  $("sidebar").classList.remove("open");
  $("viewer-name").textContent = opened.name;
  $("viewer-search").value = "";
  $("tab-file").hidden = $("viewer-open").hidden = !opened.has_file;
  $("viewer-open").href = "/documents/" + id + "/file";
  if (!viewer.open) viewer.showModal();
  opened.has_file ? showOriginal() : showText();
}

function selectTab(name) {
  $("tab-file").classList.toggle("on", name === "file");
  $("tab-text").classList.toggle("on", name === "text");
}

function showOriginal() {
  selectTab("file");
  $("viewer-count").textContent = "";
  const file = element(opened.kind === "pdf" ? "iframe" : "img");
  file.src = "/documents/" + opened.id + "/file";
  file.title = file.alt = opened.name;
  $("viewer-body").replaceChildren(file);
}

// Shows every page, marking the searched words.
function showText() {
  selectTab("text");
  const wanted = $("viewer-search").value.trim().toLowerCase();
  $("viewer-body").replaceChildren(...opened.pages.map((text, number) => {
    const page = element("section");
    if (opened.pages.length > 1) page.append(element("h3", "", "Page " + (number + 1)));
    const body = element("div", "page-text");
    let rest = text || "(No readable text on this page)";
    let at;
    while (wanted && (at = rest.toLowerCase().indexOf(wanted)) >= 0) {
      body.append(rest.slice(0, at), element("mark", "", rest.slice(at, at + wanted.length)));
      rest = rest.slice(at + wanted.length);
    }
    body.append(rest);
    page.append(body);
    return page;
  }));
  match = 0;
  showMatch(wanted);
}

function showMatch(wanted) {
  const marks = $("viewer-body").querySelectorAll("mark");
  $("viewer-count").textContent = !wanted ? "" : marks.length ? (match + 1) + " / " + marks.length : "Not found";
  marks.forEach((mark, i) => mark.classList.toggle("current", i === match));
  marks[match]?.scrollIntoView({ block: "center" });
}

$("open-doc").onclick = () => openViewer(current);
$("close-viewer").onclick = () => viewer.close();
$("tab-file").onclick = showOriginal;
$("tab-text").onclick = showText;
$("viewer-search").oninput = showText;
$("viewer-search").onkeydown = (event) => {
  const total = $("viewer-body").querySelectorAll("mark").length;
  if (event.key !== "Enter" || !total) return;
  match = (match + (event.shiftKey ? total - 1 : 1)) % total;
  showMatch(true);
};
$("viewer-copy").onclick = () => navigator.clipboard.writeText(opened.pages.join("\n\n")).then(() => {
  $("viewer-copy").textContent = "Copied ✓";
  setTimeout(() => ($("viewer-copy").textContent = "Copy text"), 1500);
});

// ---------- Research papers ----------

const dialog = $("arxiv");
function openArxiv() {
  showMenu(false);
  $("sidebar").classList.remove("open");
  dialog.showModal();
  $("arxiv-query").focus();
}
$("open-arxiv").onclick = openArxiv;
$("pick-paper").onclick = openArxiv;
$("close-arxiv").onclick = () => dialog.close();

$("arxiv-form").onsubmit = async (event) => {
  event.preventDefault();
  $("arxiv-status").textContent = "Searching…";
  $("papers").replaceChildren();
  try {
    const papers = await api("/arxiv?query=" + encodeURIComponent($("arxiv-query").value.trim()));
    $("arxiv-status").textContent = papers.length ? "" : "No papers found. Try other words.";
    $("papers").replaceChildren(...papers.map(paperCard));
  } catch (error) {
    $("arxiv-status").textContent = error.message;
  }
};

function paperCard(paper) {
  const card = element("div", "paper");
  const add = element("button", "pill", "＋ Add to chat");
  add.onclick = async () => {
    add.disabled = true;
    add.textContent = "Downloading and reading…";
    try {
      const result = await api("/arxiv/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: paper.id, title: paper.title }),
      });
      await loadDocuments();
      dialog.close();
      if (stopper) drawSidebar();
      else await openChat(result.id);
    } catch (error) {
      $("arxiv-status").textContent = error.message;
      add.disabled = false;
      add.textContent = "＋ Add to chat";
    }
  };
  card.append(
    element("strong", "", paper.title),
    element("small", "", paper.authors.join(", ") + " · " + paper.year),
    element("p", "", paper.summary.slice(0, 260) + (paper.summary.length > 260 ? "…" : "")),
    add,
  );
  return card;
}

// ---------- Asking ----------

function setBusy(busy) {
  send.textContent = busy ? "■" : "↑";
  send.title = busy ? "Stop" : "Send";
  $("clear").disabled = busy;
}

async function ask(text) {
  if (stopper || !text) return;
  const ids = documents.filter((d) => !excluded.has(d.id)).map((d) => d.id);
  if (!documents.length || (current === "all" && !ids.length)) {
    $("status").textContent = documents.length ? "Switch on at least one document." : "Upload a document first.";
    return;
  }
  $("status").textContent = "";
  messages.querySelector(".welcome")?.remove();
  addUser(text);
  const bot = addBot();
  scrollDown();
  stopper = new AbortController();
  setBusy(true);
  let written = "";

  try {
    const response = await request("/chats/" + current + "/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: text, document_ids: current === "all" ? ids : [] }),
      signal: stopper.signal,
    });
    // Read the reply line by line as it arrives.
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let finished = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop();  // the last line may be incomplete
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.detail);
        // Follow the text only if the user has not scrolled up.
        const atBottom = messages.scrollHeight - messages.scrollTop - messages.clientHeight < 80;
        if (event.type === "token") {
          written += event.text;
          if (written) setText(bot.text, written);
        } else {
          finished = true;
          finishBot(bot, event.answer);
        }
        if (atBottom) scrollDown();
      }
    }
    if (!finished) throw new Error("The answer was cut off. Please try again.");
  } catch (error) {
    if (error.name === "AbortError") {
      bot.text.textContent = (written ? written + "\n\n" : "") + "(Stopped, not saved)";
    } else {
      bot.row.classList.add("error");
      bot.text.textContent = error.message;
    }
  }
  stopper = null;
  setBusy(false);
  question.focus();
}

$("form").onsubmit = (event) => {
  event.preventDefault();  // stops the page from reloading
  if (stopper) return stopper.abort();
  const text = question.value.trim();
  if (!text) return;
  question.value = "";
  question.style.height = "auto";
  ask(text);
};

question.onkeydown = (event) => {
  // Enter sends; Shift+Enter makes a new line.
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (!stopper) $("form").requestSubmit();
  }
};
question.oninput = () => {
  question.style.height = "auto";
  question.style.height = question.scrollHeight + "px";
};

// ---------- Uploading ----------

async function upload(files) {
  const problems = [];
  let last = null;
  for (const file of files) {
    $("status").textContent = "Reading " + file.name + "…";
    const body = new FormData();
    body.append("file", file);
    try {
      last = (await api("/upload", { method: "POST", body })).id;
    } catch (error) {
      problems.push(file.name + ": " + error.message);
    }
  }
  await loadDocuments();
  if (last && !stopper) await openChat(last);
  else drawHeader();
  $("status").textContent = problems.join("\n");
}

for (const id of ["file", "image-input", "doc-input"]) {
  // Copy the list first, because upload() clears the box.
  $(id).onchange = () => {
    const files = [...$(id).files];
    $(id).value = "";
    upload(files);
  };
}

// The "+" menu in the question box.
function showMenu(show) {
  $("menu-box").hidden = !show;
  $("plus").setAttribute("aria-expanded", show);
}
$("plus").onclick = () => showMenu($("menu-box").hidden);
$("pick-image").onclick = () => { showMenu(false); $("image-input").click(); };
$("pick-doc").onclick = () => { showMenu(false); $("doc-input").click(); };
addEventListener("click", (event) => {
  if (!event.target.closest("#menu-box, #plus")) showMenu(false);
});
addEventListener("keydown", (event) => event.key === "Escape" && showMenu(false));

// Files can be dropped anywhere on the page, or a screenshot pasted.
let dragDepth = 0;
const hasFiles = (event) => event.dataTransfer.types.includes("Files");
addEventListener("dragenter", (event) => {
  if (hasFiles(event) && ++dragDepth) $("drop-screen").hidden = false;
});
addEventListener("dragleave", (event) => {
  if (hasFiles(event) && --dragDepth <= 0) $("drop-screen").hidden = true;
});
addEventListener("dragover", (event) => event.preventDefault());
addEventListener("drop", (event) => {
  event.preventDefault();  // stops the browser from opening the file
  dragDepth = 0;
  $("drop-screen").hidden = true;
  if (event.dataTransfer.files.length) upload([...event.dataTransfer.files]);
});
addEventListener("paste", (event) => {
  const files = [...event.clipboardData.files];
  if (!files.length) return;
  event.preventDefault();
  // Pasted screenshots are all called "image.png", so add the time.
  upload(files.map((f) => new File([f], "pasted-" + Date.now() + "-" + f.name, { type: f.type })));
});

// ---------- Header buttons ----------

$("clear").onclick = async () => {
  if (!confirm("Clear this chat?")) return;
  await api("/chats/" + current + "/messages", { method: "DELETE" });
  await openChat(current);
};
$("status").onclick = () => ($("status").textContent = "");
$("menu").onclick = () => $("sidebar").classList.toggle("open");
$("theme").onclick = () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
};

function setColor(color) {
  document.documentElement.dataset.color = color;
  localStorage.setItem("color", color);
}
for (const dot of $("colors").children) dot.onclick = () => setColor(dot.dataset.color);
setColor(localStorage.getItem("color") || "violet");

document.documentElement.dataset.theme = localStorage.getItem("theme") || "light";
// ---------- Accounts (public demo) ----------

let signingUp = false;

function showAuth(show) {
  document.body.classList.remove("checking");
  document.body.classList.toggle("locked", show);
  if (show) $("auth-user").focus();
}

function startApp() {
  showAuth(false);
  const history = api("/chats/" + current + "/messages");
  return loadDocuments().then(() => openChat(current, history));
}

$("auth-switch").onclick = () => {
  signingUp = !signingUp;
  $("auth-title").textContent = signingUp ? "Create your account" : "Welcome back";
  $("auth-text").textContent = signingUp ? "Your documents will be saved to it." : "Log in to see your documents.";
  $("auth-submit").textContent = signingUp ? "Sign up" : "Log in";
  $("auth-switch").textContent = signingUp ? "Already have an account? Log in" : "New here? Create an account";
  $("auth-pass").autocomplete = signingUp ? "new-password" : "current-password";
  $("auth-error").textContent = "";
};

$("auth-form").onsubmit = async (event) => {
  event.preventDefault();
  $("auth-error").textContent = "";
  $("auth-submit").disabled = true;
  try {
    const me = await api(signingUp ? "/signup" : "/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: $("auth-user").value.trim(), password: $("auth-pass").value }),
    });
    $("auth-pass").value = "";
    $("who").textContent = me.username;
    await startApp();
  } catch (error) {
    $("auth-error").textContent = error.message;
  }
  $("auth-submit").disabled = false;
};

$("logout").onclick = () => $("logout-ask").showModal();
$("logout-cancel").onclick = () => $("logout-ask").close();
$("logout-confirm").onclick = async () => {
  $("logout-confirm").disabled = true;
  try {
    await api("/logout", { method: "POST" });
    location.reload();
  } catch (error) {
    $("logout-confirm").disabled = false;
    $("status").textContent = error.message;
  }
};

Promise.all([api("/health"), api("/me").catch(() => null)])
  .then(async ([info, me]) => {
    demo = info.demo;
    if (!demo) return startApp();
    document.querySelector("#sidebar .section").hidden = true;
    $("upload-label").textContent = "＋ Upload your own documents";
    $("note").textContent = "Your documents are saved to your account. Files are processed by Groq, so do not upload private ones.";
    $("who").hidden = $("logout").hidden = false;
    if (!me) return showAuth(true);  // not logged in yet
    $("who").textContent = me.username;
    await startApp();
  })
  .catch((error) => {
    document.body.classList.remove("checking");
    $("status").textContent = error.message;
  });
