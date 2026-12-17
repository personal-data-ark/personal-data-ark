// The mock AI's page (docs/designs/mock-ai-page.md, DR-331). Every answer and every label is put in the page with
// textContent, never as markup: an answer is data from the made-up life, whatever characters it holds. The run's key
// comes from the address's fragment, is kept in this tab's sessionStorage, and is sent on every API call in a header.
// Nothing here runs on a timer: the page asks the server only when the user presses something, or comes back to the
// tab.
"use strict";

(function () {
  const KEY_HEADER = "X-Mock-AI-Key";
  const $ = (id) => document.getElementById(id);
  let key = null;
  let state = null;

  function takeKey() {
    const found = /(?:^|[#&])key=([A-Za-z0-9_-]+)/.exec(location.hash || "");
    if (found) {
      sessionStorage.setItem("mockai-key", found[1]);
      history.replaceState(null, "", location.pathname);   // off the address bar; kept for this tab alone
    }
    return sessionStorage.getItem("mockai-key");
  }

  async function api(method, path, body) {
    const init = { method, headers: { [KEY_HEADER]: key }, cache: "no-store", credentials: "omit" };
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    const response = await fetch(path, init);
    if (response.status === 403) {
      throw new Error("The mock AI refused this tab: open the address its window printed, with its key.");
    }
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch (e) {
      data = null;
    }
    if (!response.ok) {
      throw new Error((data && data.error) || "The mock AI answered " + response.status + ".");
    }
    return data;
  }

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  let stateProblem = false;       // the problem shown is the state's own (refresh's), not an action's

  // What went wrong with what the user just pressed: shown until their next action, and brought into view.
  function problem(text) {
    const p = $("problem");
    p.textContent = text || "";
    p.hidden = !text;
    stateProblem = false;
    if (text) p.scrollIntoView({ block: "nearest" });
  }

  function refusal(found) {
    let text = found.message;
    if (found.fix && (found.fix.say || found.fix.run)) {
      text += ". What to do: " + (found.fix.say || found.fix.run);
    }
    return text;
  }

  // --- the state ------------------------------------------------------------------------------------------------

  async function refresh() {
    try {
      state = await api("GET", "/api/state");
    } catch (e) {
      problem(e.message);
      stateProblem = true;
      return;
    }
    // A state read well clears its own problem alone: every action reads the state again once it is over, and a
    // refusal it had just shown was wiped at once (DR-395).
    if (stateProblem) problem("");
    render();
  }

  function render() {
    const sign = state.sign_in;
    $("sign-in-state").textContent = sign.said + (sign.tools ? " " + sign.tools + " tools offered." : "");
    $("sign-in").hidden = sign.state === "signed-in";
    $("free-purpose").textContent = state.free.purpose;
    const steps = $("step");
    const chosen = steps.value || (state.steps[0] && state.steps[0].step);
    steps.replaceChildren(...state.steps.map((s) => {
      const option = el("option", s.title);
      option.value = s.step;
      return option;
    }));
    steps.value = chosen;
    const domains = $("free-domain");
    if (!domains.options.length) {
      domains.replaceChildren(...state.free.domains.map((d) => {
        const option = el("option", d);
        option.value = d;
        return option;
      }));
    }
    renderStep();
  }

  const STATES = {
    none: "not started",
    "in-progress": "under way",
    passed: "done: its verdicts passed",
    failed: "failed: start it again",
  };

  function renderStep() {
    const step = state.steps.find((s) => s.step === $("step").value);
    if (!step) return;
    $("step-state").textContent = "This step: " + (STATES[step.state] || step.state) + ".";
    $("step-acts").replaceChildren(...step.acts.map((a) => el("li", a)));
    $("step-questions").replaceChildren(...step.questions.map((q) => {
      const button = el("button", q.label);
      button.type = "button";
      if (q.call === "collect") {
        button.className = "quiet";
        button.disabled = !step.has_ticket;
      }
      button.addEventListener("click", () => send({ step: step.step, call: q.call }, q.label));
      return button;
    }));
  }

  // --- a question sent, and its answer shown ---------------------------------------------------------------------

  let busy = false;

  async function send(body, label) {
    if (busy) return;
    busy = true;
    document.body.classList.add("busy");
    problem("");
    try {
      const out = await api("POST", "/api/send", body);
      if (out.refused) {
        problem(refusal(out.refused));
      } else {
        show(out, body, label);
      }
    } catch (e) {
      problem(e.message);
    } finally {
      busy = false;
      document.body.classList.remove("busy");
      await refresh();
    }
  }

  function crossedLine(c) {
    const parts = [
      "Level used: " + (c.level || "none named"),
      "Status: " + (c.status || "none"),
    ];
    if (c.reason) parts.push("Reason: " + c.reason);
    parts.push("Crossed: people as placeholders " + c.placeholders + ", contact placeholders " + c.contacts + ", " +
               (c.ticket ? "a ticket" : "no ticket"));
    parts.push("took " + c.ms + " ms");
    return parts.join("  |  ");
  }

  // The gateway's text, whole, with each placeholder and ticket wrapped in a span the code found: the text itself is
  // never changed, and each mark carries its word (CSS shows it beside the mark; screen readers read its label).
  function marked(text, marks) {
    const out = [];
    let at = 0;
    for (const [start, end, kind] of marks) {
      if (start < at || end > text.length) continue;
      if (start > at) out.push(document.createTextNode(text.slice(at, start)));
      const span = el("span", text.slice(start, end), "mark");
      span.dataset.kind = kind;
      span.title = kind;
      span.setAttribute("aria-label", text.slice(start, end) + " (" + kind + ")");
      out.push(span);
      at = end;
    }
    if (at < text.length) out.push(document.createTextNode(text.slice(at)));
    return out;
  }

  function show(out, body, label) {
    const card = $("answer-template").content.firstElementChild.cloneNode(true);
    card.querySelector(".call").textContent = out.call;
    card.querySelector(".crossed").textContent = crossedLine(out.crossed);
    if (out.compare) {
      const compare = card.querySelector(".compare");
      compare.textContent = "Since the last answer to this question: " + out.compare;
      compare.hidden = false;
    }
    if (out.from === "connector") {
      card.querySelector(".answer-head").textContent = "The answer, in the connector's own words:";
    }
    card.querySelector(".text").replaceChildren(...marked(out.answer, out.marks || []));
    card.querySelector(".said-text").textContent = out.said || "";
    if (out.step) {
      card.querySelector(".said").after(el("p", "Step " + out.step.step + ": " +
        (STATES[out.step.state] || out.step.state) +
        (out.step.said ? (out.step.state === "in-progress" ? " (still to come: " : " (") + out.step.said + ")" : ""),
        "step-line"));
    }
    const actions = card.querySelector(".actions");
    const again = el("button", "Ask again");
    again.type = "button";
    again.addEventListener("click", () => send(body, label));
    actions.append(again);
    if (body.step === "ticket" && out.crossed.ticket) {
      const collect = el("button", "Collect with its ticket", "quiet");
      collect.type = "button";
      collect.addEventListener("click", () => send({ step: "ticket", call: "collect" }, "Collect with its ticket"));
      actions.append(collect);
    }
    $("no-answers").hidden = true;
    $("answer-list").prepend(card);
    card.scrollIntoView({ block: "nearest" });
  }

  // --- the controls ------------------------------------------------------------------------------------------------

  function wire() {
    $("step").addEventListener("change", renderStep);
    for (const radio of document.querySelectorAll("input[name=tool]")) {
      radio.addEventListener("change", () => {
        const ask = document.querySelector("input[name=tool]:checked").value === "ask";
        $("free-question-row").hidden = !ask;
        $("free-domain-row").hidden = ask;
      });
    }
    $("free-send").addEventListener("click", () => {
      const tool = document.querySelector("input[name=tool]:checked").value;
      if (tool === "ask") {
        const question = $("free-question").value.trim();
        if (!question) {
          problem("Type a question first.");
          return;
        }
        send({ tool, question }, question);
      } else {
        send({ tool, domain: $("free-domain").value }, "Read " + $("free-domain").value);
      }
    });
    $("start-again").addEventListener("click", async () => {
      problem("");
      try {
        await api("POST", "/api/start-again", { step: $("step").value });
      } catch (e) {
        problem(e.message);
      }
      await refresh();
    });
    $("sign-in-button").addEventListener("click", async () => {
      problem("");
      try {
        const out = await api("POST", "/api/sign-in", {});
        if (out.refused) {
          problem(refusal(out.refused));
        } else {
          window.open(out.open, "_blank", "noopener");
        }
      } catch (e) {
        problem(e.message);
      }
      await refresh();
    });
    $("refresh").addEventListener("click", () => {
      problem("");
      refresh();
    });
    $("sign-out").addEventListener("click", async () => {
      problem("");
      try {
        await api("POST", "/api/sign-out", {});
      } catch (e) {
        problem(e.message);
      }
      await refresh();
    });
    $("stop").addEventListener("click", async () => {
      try {
        await api("POST", "/api/stop", {});
      } catch (e) {
        // it may have gone before it answered
      }
      $("main").hidden = true;
      $("foot").hidden = true;
      problem("The mock AI has stopped. Run python -m demo.mockai in your window to start it again.");
    });
    // back from the connector's sign-in tab, or from the Ark's page: the state again (no timer)
    window.addEventListener("focus", () => { if (!busy && $("main").hidden === false) refresh(); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    key = takeKey();
    if (!key) {
      $("no-key").hidden = false;
      return;
    }
    $("main").hidden = false;
    $("foot").hidden = false;
    wire();
    refresh();
  });
})();
