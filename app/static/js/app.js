const board = document.getElementById("board");

if (board) {
  const role = board.dataset.role;
  const byId = id => document.getElementById(id);
  const forwardPath = ["submitted", "reviewed", "shortlisted", "hired"];
  const transitions = {
    submitted: [{ label: "Mark reviewed", action: "mark_reviewed", target: "reviewed" }],
    reviewed: [
      { label: "Shortlist", action: "shortlist", target: "shortlisted" },
      { label: "Reject", action: "reject", target: "rejected" }
    ],
    shortlisted: [
      { label: "Hire", action: "hire", target: "hired" },
      { label: "Reject", action: "reject", target: "rejected" }
    ]
  };
  const knownStatuses = new Set([...forwardPath, "pending", "published", "rejected", "withdrawn"]);
  const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
  const timeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });
  let jobs;
  let editId = null;
  let applicantRequest = 0;
  let messageOrigin;

  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "icon");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", document.body.dataset.icons + "#" + name);
    svg.append(use);
    return svg;
  }

  function message(text, error = false) {
    const box = byId("board-message");
    if (!box.contains(document.activeElement)) messageOrigin = document.activeElement;
    byId("board-message-text").textContent = text;
    box.classList.toggle("error", error);
    box.classList.toggle("success", !error);
    box.hidden = false;
    byId("board-announcement").textContent = "System Message. " + text;
  }

  byId("dismiss-board-message").addEventListener("click", () => {
    byId("board-message").hidden = true;
    byId("board-announcement").textContent = "";
    if (messageOrigin?.isConnected) messageOrigin.focus({ preventScroll: true });
  });

  async function api(path, method = "GET", data = {}) {
    const options = { method, credentials: "same-origin" };
    if (method !== "GET") {
      options.headers = {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content
      };
      options.body = JSON.stringify(data);
    }
    const url = new URL("/api" + path, location.origin);
    const response = await fetch(url, options);
    if (!response.headers.get("content-type")?.includes("application/json")) {
      throw new Error("Your session may have expired. Please sign in again.");
    }
    const result = await response.json();
    if (!response.ok || result.ok === false) {
      const detail = result.detail || result.error;
      throw new Error(typeof detail === "string" ? detail : "Request failed. Check the entered details.");
    }
    return result;
  }

  async function run(action, loadingId) {
    try {
      await action();
    } catch (error) {
      const list = byId(loadingId);
      if (list?.querySelector(".loading-state")) {
        list.replaceChildren(emptyState("Could not load this section. Refresh the page to try again."));
      }
      message(error.message, true);
    }
  }

  function bindAction(control, action, loadingId) {
    control.addEventListener("click", async () => {
      const hadFocus = document.activeElement === control;
      control.disabled = true;
      try {
        await run(action, loadingId);
      } finally {
        control.disabled = false;
        if (hadFocus && control.isConnected && document.activeElement === document.body) control.focus();
      }
    });
  }

  function button(label, action, style = "", glyph) {
    const item = element("button", label, "board-button " + style);
    item.type = "button";
    if (glyph) item.prepend(icon(glyph));
    bindAction(item, action);
    return item;
  }

  function statusLabel(status) {
    return status ? status.charAt(0).toUpperCase() + status.slice(1) : "Unknown";
  }

  function statusBadge(status) {
    const badge = element("span", statusLabel(status), "status-badge");
    if (knownStatuses.has(status)) badge.classList.add(status);
    return badge;
  }

  function card(title, subtitle, status, glyph) {
    const item = element("article", null, "board-card");
    const header = element("header", null, "card-heading");
    const insignia = element("span", null, "card-insignia");
    insignia.append(icon(glyph));
    const identity = element("div", null, "card-identity");
    identity.append(element("h3", title));
    if (subtitle) identity.append(element("p", subtitle, "card-meta"));
    header.append(insignia, identity);
    if (status) header.append(statusBadge(status));
    item.append(header);
    return item;
  }

  function emptyState(text) {
    const item = element("div", null, "empty-state");
    item.append(icon("inbox"), element("p", text));
    return item;
  }

  function showList(id, items, render, empty) {
    const content = document.createDocumentFragment();
    if (items.length === 0) content.append(emptyState(empty));
    else items.forEach(item => content.append(render(item)));
    byId(id).replaceChildren(content);
    const counter = board.querySelector('[data-count="' + id + '"]');
    if (counter) {
      counter.textContent = items.length;
      counter.hidden = false;
    }
  }

  function safeLink(url) {
    try {
      const link = new URL(url);
      return ["https:", "http:"].includes(link.protocol) ? link.href : null;
    } catch {
      return null;
    }
  }

  function jobCard(job) {
    const item = card(job.title, job.company, job.status, "briefcase");
    item.classList.add("job-card");
    const date = new Date(job.deadline + "T00:00:00Z");
    const due = element("span", "Deadline " + (Number.isNaN(date.getTime()) ? job.deadline : dateFormat.format(date)));
    due.prepend(icon("clock"));
    const external = job.apply_mode === "external";
    const method = element("span", external ? "External application" : "Apply on HireBoard");
    method.prepend(icon(external ? "external" : "layers"));
    const facts = element("div", null, "job-facts");
    facts.append(due, method);
    item.append(element("p", job.description, "job-description"), facts);
    return item;
  }

  function setDisclosure(control, panel, open) {
    panel.hidden = !open;
    control.setAttribute("aria-expanded", String(open));
  }

  function applyForm(job) {
    const form = element("form", null, "application-form");
    form.id = "apply-" + job.id;
    const letter = element("textarea", null, "form-control");
    letter.id = "letter-" + job.id;
    letter.rows = 3;
    letter.required = true;
    const resume = element("textarea", null, "form-control");
    resume.id = "resume-" + job.id;
    resume.rows = 3;
    const label1 = element("label", "Cover letter", "form-label");
    label1.htmlFor = letter.id;
    const label2 = element("label", "Resume text (optional if already on file)", "form-label");
    label2.htmlFor = resume.id;
    const submit = element("button", "Submit application", "board-button");
    submit.type = "submit";
    form.append(label1, letter, label2, resume, submit);
    return form;
  }

  function graduateJob(job) {
    const item = jobCard(job);
    if (role !== "graduate") return item;

    if (job.apply_mode === "external") {
      const url = safeLink(job.external_url);
      if (url) {
        const link = element("a", "Apply on company website", "board-button secondary");
        link.prepend(icon("external"));
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        item.append(link);
      } else {
        item.append(element("p", "External application link unavailable.", "card-meta"));
      }
    } else if (job.apply_mode === "collect") {
      const form = applyForm(job);
      const trigger = button("Apply for this job", () => {
        setDisclosure(trigger, form, form.hidden);
        if (!form.hidden) form.querySelector("textarea").focus();
      });
      trigger.setAttribute("aria-controls", form.id);
      setDisclosure(trigger, form, false);
      form.addEventListener("submit", async event => {
        event.preventDefault();
        const submit = form.querySelector('button[type="submit"]');
        submit.disabled = true;
        await run(async () => {
          await api("/graduates/applications", "POST", {
            listing_id: job.id,
            cover_letter: byId("letter-" + job.id).value,
            resume_text: byId("resume-" + job.id).value || null
          });
          form.reset();
          setDisclosure(trigger, form, false);
          if (document.activeElement === document.body || form.contains(document.activeElement)) {
            trigger.focus({ preventScroll: true });
          }
          message("Application submitted.");
          await loadApplications();
        });
        submit.disabled = false;
      });
      item.append(trigger, form);
    }
    return item;
  }

  function renderJobs() {
    if (!jobs) return;
    const search = byId("job-search")?.value.toLowerCase() || "";
    const matches = jobs.filter(job =>
      [job.title, job.company, job.description].join(" ").toLowerCase().includes(search)
    );
    showList("job-list", matches, graduateJob, "No matching jobs found.");
  }

  async function loadJobs() {
    jobs = (await api("/jobs")).jobs;
    renderJobs();
  }

  function historyReader(applicationId) {
    let pending;
    return () => {
      // Share an in-flight read when a terminal track and its log both need history.
      pending ??= api("/applications/" + applicationId + "/history")
        .then(result => result.history)
        .finally(() => { pending = undefined; });
      return pending;
    };
  }

  function progressStep(status, state) {
    const step = element("li", null, "progress-step " + state);
    const marker = element("span", null, "stage-marker");
    marker.setAttribute("aria-hidden", "true");
    if (state === "complete") marker.append(icon("check"));
    if (state === "current") {
      step.setAttribute("aria-current", "step");
      if (status === "hired") marker.append(icon("award"));
      if (status === "rejected" || status === "withdrawn") marker.append(icon("close"));
    }
    const phase = { complete: "Completed", current: "Current", future: "Possible" };
    step.append(marker, element("span", statusLabel(status), "stage-name"), element("span", phase[state], "stage-phase"));
    return step;
  }

  function rejectionBranch(sources) {
    const branch = element("div", null, "progress-branch");
    branch.dataset.sources = sources.join(" ");
    const rails = element("span", null, "branch-rails");
    rails.setAttribute("aria-hidden", "true");
    const outcome = element("div", null, "branch-outcome");
    outcome.append(
      element("strong", "Rejected"),
      element("span", "Possible from " + sources.map(statusLabel).join(" or "))
    );
    branch.append(rails, outcome);
    return branch;
  }

  function applicationProgress(app, readHistory, updated) {
    const progress = element("section", null, "application-progress");
    progress.dataset.status = app.status;
    if (updated) progress.classList.add(app.status === "hired" ? "hire-earned" : "stage-updated");
    const heading = element("h4", "Application progress", "progress-heading");
    heading.id = "progress-" + app.id;
    heading.tabIndex = -1;
    heading.prepend(icon("path"));
    progress.setAttribute("aria-labelledby", heading.id);
    const header = element("header", null, "progress-header");
    const terminalStatus = ["hired", "rejected", "withdrawn"].includes(app.status);
    header.append(heading, element("span", terminalStatus ? "Final status" : "Current status", "progress-mode"));
    const map = element("div", null, "progress-map");
    const track = element("ol", null, "progress-track");
    track.setAttribute("role", "list");
    map.append(track);
    progress.append(header, map);

    const current = forwardPath.indexOf(app.status);
    if (current === -1) {
      const terminal = progressStep(app.status, "current");
      track.append(terminal);
      if (app.status === "rejected") {
        readHistory().then(history => {
          const last = history.at(-1);
          if (last?.new_status !== "rejected" || !["reviewed", "shortlisted"].includes(last.previous_status)) return;
          // The recorded rejection edge identifies which part of the forward path was reached.
          const previous = forwardPath.indexOf(last.previous_status);
          terminal.before(...forwardPath.slice(0, previous + 1).map(status => progressStep(status, "complete")));
        }).catch(() => {
          // The current status remains valid. Opening history lets the user retry the read.
        });
      }
    } else {
      forwardPath.forEach((status, index) => {
        track.append(progressStep(status, index < current ? "complete" : index === current ? "current" : "future"));
      });

      const rejectionSources = forwardPath.slice(current).filter(status =>
        transitions[status]?.some(transition => transition.target === "rejected")
      );
      if (rejectionSources.length) map.append(rejectionBranch(rejectionSources));
    }
    return progress;
  }

  function historyEntry(entry) {
    const line = element("li", null, "history-entry");
    const change = element("div", null, "history-change");
    const arrow = element("span", "→");
    arrow.setAttribute("aria-hidden", "true");
    change.append(element("span", statusLabel(entry.previous_status), "history-source"),
      element("span", " to ", "visually-hidden"), arrow, statusBadge(entry.new_status));
    // SQLite can serialize the stored UTC timestamp without an offset.
    const iso = entry.timestamp.replace(" ", "T");
    const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : iso + "Z");
    const meta = element("div", null, "history-meta");
    if (Number.isNaN(date.getTime())) {
      meta.append(element("span", entry.timestamp));
    } else {
      const time = element("time", timeFormat.format(date));
      time.dateTime = date.toISOString();
      meta.append(time);
    }
    meta.append(element("span", "Changed by user #" + entry.actor_id));
    line.append(change, meta);
    return line;
  }

  function historyPanel(applicationId, readHistory) {
    const panel = element("div", null, "history-panel");
    panel.id = "history-" + applicationId;
    const trigger = button("View history", async () => {
      if (!panel.hidden) {
        setDisclosure(trigger, panel, false);
        trigger.textContent = "View history";
        return;
      }
      const history = await readHistory();
      const heading = element("h4", "Status history");
      heading.prepend(icon("clock"));
      panel.replaceChildren(heading);
      if (!history.length) panel.append(element("p", "No status changes yet.", "history-empty"));
      else {
        const log = element("ol", null, "history-log");
        log.setAttribute("role", "list");
        history.forEach(entry => log.append(historyEntry(entry)));
        panel.append(log);
      }
      setDisclosure(trigger, panel, true);
      trigger.textContent = "Hide history";
    }, "secondary");
    trigger.setAttribute("aria-controls", panel.id);
    setDisclosure(trigger, panel, false);
    return [trigger, panel];
  }

  async function loadApplications() {
    const result = await api("/graduates/applications");
    showList("application-list", result.applications, app => {
      const job = jobs?.find(item => item.id === app.listing_id);
      const item = card(job ? job.title : "Listing #" + app.listing_id, "Application #" + app.id, app.status, "path");
      const readHistory = historyReader(app.id);
      const [historyTrigger, history] = historyPanel(app.id, readHistory);
      const actions = element("div", null, "button-row");
      actions.append(historyTrigger);
      item.append(applicationProgress(app, readHistory), actions, history);
      return item;
    }, "You have not submitted any applications yet.");
  }

  async function loadNotifications() {
    const result = await api("/graduates/notifications");
    showList("notification-list", [...result.notifications].reverse(), note => {
      const item = element("article", null, "notification");
      item.append(icon("bell"), element("p", note.message));
      return item;
    }, "No notifications yet.");
  }

  async function startGraduate() {
    bindAction(byId("subscribe"), async () => {
      await api("/graduates/subscribe", "POST");
      message("You are subscribed to job alerts.");
    });
    bindAction(byId("refresh-notifications"), loadNotifications, "notification-list");
    await Promise.all([
      run(loadJobs, "job-list").then(() => run(loadApplications, "application-list")),
      run(loadNotifications, "notification-list")
    ]);
  }

  function resetListingForm() {
    editId = null;
    byId("listing-form").reset();
    byId("listing-heading").textContent = "Create a job listing";
    byId("listing-submit").textContent = "Submit for approval";
    byId("cancel-edit").hidden = true;
    toggleExternal();
  }

  function toggleExternal() {
    const external = byId("apply-mode").value === "external";
    byId("external-field").hidden = !external;
    byId("external-url").required = external;
    byId("external-url").disabled = !external;
  }

  function editListing(job) {
    editId = job.id;
    const form = byId("listing-form");
    ["title", "company", "description", "apply_mode", "deadline", "external_url"].forEach(name => {
      form.elements.namedItem(name).value = job[name] || "";
    });
    byId("listing-heading").textContent = "Edit rejected listing";
    byId("listing-submit").textContent = "Save changes";
    byId("cancel-edit").hidden = false;
    toggleExternal();
    byId("new-listing").scrollIntoView();
    byId("job-title").focus({ preventScroll: true });
  }

  async function loadListings() {
    const result = await api("/employer/listings");
    showList("listing-list", result.listings, job => {
      const item = jobCard(job);
      const actions = element("div", null, "button-row");
      actions.append(button("View applicants", () => loadApplicants(job), "secondary", "users"));
      if (job.status === "rejected") {
        actions.append(button("Edit listing", () => editListing(job), "secondary"));
        actions.append(button("Resubmit", async () => {
          await api("/employer/listings/" + job.id + "/resubmit", "POST");
          message("Listing resubmitted for approval.");
          await loadListings();
        }));
      }
      item.append(actions);
      return item;
    }, "No listings yet. Create a job listing above.");
  }

  function applicantCard(app, { updated = false, detailsOpen = false, historyOpen = false } = {}) {
    const item = card("Application #" + app.id, "Graduate #" + app.graduate_id, app.status, "user");
    const readHistory = historyReader(app.id);
    const progress = applicationProgress(app, readHistory, updated);
    const [historyTrigger, history] = historyPanel(app.id, readHistory);
    const details = element("details", null, "applicant-details");
    details.open = detailsOpen;
    details.append(element("summary", "Cover letter and resume"), element("h4", "Cover letter"),
      element("p", app.cover_letter), element("h4", "Resume"), element("p", app.resume_text));

    const actions = element("div", null, "button-row applicant-actions");
    const controls = (Object.hasOwn(transitions, app.status) ? transitions[app.status] : []).map(({ label, action, target }) => {
      const control = element("button", label, "board-button");
      control.type = "button";
      if (target === "rejected") control.classList.add("danger");
      if (target === "hired") {
        control.classList.add("hire-action");
        control.prepend(icon("award"));
      }

      control.addEventListener("click", () => run(async () => {
        const hadFocus = document.activeElement === control;
        controls.forEach(item => { item.disabled = true; });
        try {
          const result = await api("/applications/" + app.id + "/transition", "POST", { action });
          if (item.isConnected) {
            const current = applicantCard(result.application, {
              updated: result.changed,
              detailsOpen: details.open,
              historyOpen: !history.hidden
            });
            item.replaceWith(current);
            if (hadFocus && document.activeElement === document.body) {
              current.querySelector(".progress-heading").focus({ preventScroll: true });
            }
          }
          message(result.changed ? "Application moved to " + statusLabel(result.application.status) + "." : "Application status unchanged.");
        } finally {
          controls.forEach(item => { item.disabled = false; });
          if (hadFocus && control.isConnected && document.activeElement === document.body) control.focus();
        }
      }));
      return control;
    });

    actions.append(...controls, historyTrigger);
    item.append(progress, details, actions, history);
    if (historyOpen) historyTrigger.click();
    return item;
  }

  async function loadApplicants(job) {
    const request = ++applicantRequest;
    const result = await api("/listings/" + job.id + "/applicants");
    if (request !== applicantRequest) return;
    const heading = byId("applicant-heading");
    heading.textContent = "Applications for " + job.title;
    byId("applicant-context").classList.remove("empty-state");
    showList("applicant-list", result.applicants, applicantCard, "No applications for this listing yet.");
    byId("applicants").scrollIntoView();
    heading.focus({ preventScroll: true });
  }

  async function startEmployer() {
    const form = byId("listing-form");
    byId("apply-mode").addEventListener("change", toggleExternal);
    byId("cancel-edit").addEventListener("click", () => {
      resetListingForm();
      byId("job-title").focus();
    });
    toggleExternal();
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const submit = byId("listing-submit");
      submit.disabled = true;
      await run(async () => {
        const data = Object.fromEntries(new FormData(form));
        if (data.apply_mode !== "external") data.external_url = null;
        const editing = editId !== null;
        await api(editing ? "/employer/listings/" + editId : "/employer/listings",
          editing ? "PUT" : "POST", data);
        resetListingForm();
        message(editing ? "Listing updated. Resubmit when ready." : "Listing submitted for approval.");
        await loadListings();
      });
      submit.disabled = false;
    });
    await run(loadListings, "listing-list");
  }

  async function loadUnassignedUsers() {
    const users = await api("/users?unassigned_only=true");
    showList("unassigned-list", users, user => {
      const item = card(user.username, user.email, null, "user");
      const form = element("form", null, "application-form");
      const accountRole = element("select", null, "form-select");
      accountRole.id = "role-" + user.id;
      for (const [value, label] of [["", "Choose a role"], ["employer", "Employer"], ["graduate", "Graduate"]]) {
        const option = element("option", label);
        option.value = value;
        accountRole.append(option);
      }
      accountRole.required = true;
      const roleLabel = element("label", "Verified account role", "form-label");
      roleLabel.htmlFor = accountRole.id;
      const programme = element("select", null, "form-select");
      programme.id = "programme-" + user.id;
      for (const [value, label] of [["", "Choose verified programme"], ["DCIT", "DCIT"], ["OTHER", "Other programme"]]) {
        const option = element("option", label);
        option.value = value;
        programme.append(option);
      }
      const programmeLabel = element("label", "Verified graduate programme", "form-label");
      programmeLabel.htmlFor = programme.id;
      const toggleProgramme = () => {
        const graduate = accountRole.value === "graduate";
        programme.hidden = programmeLabel.hidden = !graduate;
        programme.disabled = !graduate;
        programme.required = graduate;
      };
      accountRole.addEventListener("change", toggleProgramme);
      toggleProgramme();
      const submit = element("button", "Assign role", "board-button");
      submit.type = "submit";
      form.append(roleLabel, accountRole, programmeLabel, programme, submit);
      form.addEventListener("submit", async event => {
        event.preventDefault();
        submit.disabled = true;
        await run(async () => {
          await api("/users/" + user.id + "/role", "PATCH", {
            role: accountRole.value,
            programme: accountRole.value === "graduate" ? programme.value : null
          });
          message("Role assigned. The user can refresh their dashboard to access it.");
          await loadUnassignedUsers();
        });
        submit.disabled = false;
      });
      item.append(form);
      return item;
    }, "No accounts are awaiting role assignment.");
  }

  async function loadPending() {
    const pending = (await api("/admin/listings/pending")).listings;
    showList("pending-list", pending, job => {
      const item = jobCard(job);
      const actions = element("div", null, "button-row");
      for (const [label, action] of [["Approve & publish", "publish"], ["Reject", "reject"]]) {
        actions.append(button(label, async () => {
          await api("/admin/listings/" + job.id + "/" + action, "POST");
          message(action === "publish" ? "Listing published." : "Listing rejected.");
          await loadAdmin();
        }, action === "reject" ? "danger" : ""));
      }
      item.append(actions);
      return item;
    }, "No listings are waiting for approval.");
  }

  async function loadPublished() {
    const published = (await api("/jobs")).jobs;
    showList("published-list", published, job => {
      const item = jobCard(job);
      item.append(button("Export applicants", async () => {
        const result = await api("/admin/listings/" + job.id + "/export");
        const blob = new Blob([JSON.stringify(result.package, null, 2)], { type: "application/json" });
        const link = document.createElement("a");
        const url = URL.createObjectURL(blob);
        link.href = url;
        link.download = "applicants-" + job.id + ".json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        message("Applicant package downloaded.");
      }, "secondary", "download"));
      return item;
    }, "No active published jobs.");
  }

  async function loadAdmin() {
    await Promise.all([
      run(loadPending, "pending-list"),
      run(loadPublished, "published-list"),
      run(loadUnassignedUsers, "unassigned-list")
    ]);
  }

  byId("job-search")?.addEventListener("input", renderJobs);
  if (role === "graduate") startGraduate();
  else if (role === "employer") startEmployer();
  else if (role === "admin") {
    bindAction(byId("refresh-admin"), loadAdmin);
    loadAdmin();
  } else run(loadJobs, "job-list");
}
