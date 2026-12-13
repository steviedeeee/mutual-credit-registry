/* The member PWA. Vanilla JavaScript: no build step, no framework.
 *
 * Every screen fetches fresh data from the JSON API. The service worker caches
 * only the shell, so the app opens offline and then tells the member that the
 * account needs a connection.
 */
(function () {
  "use strict";

  var body = document.body;
  var API = body.dataset.apiBase;
  var APP = body.dataset.appUrl;
  var SW_URL = body.dataset.swUrl;
  var CSRF = (document.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";
  var main = document.getElementById("app-main");
  var toast = document.getElementById("toast");
  var state = { me: null, installPrompt: null };
  var toastTimer = null;

  function h(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function money(minor) {
    var value = Number(minor || 0);
    var sign = value < 0 ? "-" : "";
    var digits = String(Math.abs(Math.round(value))).padStart(3, "0");
    return sign + digits.slice(0, -2) + "." + digits.slice(-2);
  }

  function signedMoney(minor) {
    var value = Number(minor || 0);
    return (value > 0 ? "+" : "") + money(value);
  }

  function dateLabel(iso) {
    if (!iso) return "";
    var date = new Date(iso + "T00:00:00");
    if (isNaN(date.getTime())) return iso;
    return date.toLocaleDateString("en-GB", {
      day: "numeric",
      month: "short",
      year: "numeric"
    });
  }

  function todayIso() {
    var now = new Date();
    var offset = now.getTimezoneOffset();
    return new Date(now.getTime() - offset * 60000).toISOString().slice(0, 10);
  }

  function showToast(message, isError) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.toggle("error", Boolean(isError));
    toast.hidden = false;
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toast.hidden = true;
    }, 3200);
  }

  function showError(error) {
    main.innerHTML =
      '<div class="card">' +
      '<h2 class="page-title">Something went wrong</h2>' +
      '<p class="muted">' + h(error && error.message ? error.message : error) + "</p>" +
      '<p style="margin-top:1rem"><button class="btn" id="retry">Try again</button></p>' +
      "</div>";
    var retry = document.getElementById("retry");
    if (retry) retry.addEventListener("click", renderRoute);
  }

  async function api(path, options) {
    options = options || {};
    var headers = Object.assign(
      { "X-CSRFToken": CSRF, "Accept": "application/json" },
      options.headers || {}
    );
    if (options.body) headers["Content-Type"] = "application/json";
    var response;
    try {
      response = await fetch(API + path, Object.assign({}, options, { headers: headers }));
    } catch (error) {
      throw new Error("The connection was lost. Please try again.");
    }
    if (response.status === 401) {
      window.location.href =
        "/login/?next=" +
        encodeURIComponent(window.location.pathname + window.location.hash);
      throw new Error("Sign in required.");
    }
    var data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) {
      throw new Error(data.error || "The request did not succeed.");
    }
    return data;
  }

  async function loadMe() {
    state.me = await api("/me");
    var label = document.getElementById("pwa-member");
    if (label) label.textContent = "Trading number " + state.me.membership.member_number;
    return state.me;
  }

  function routeInfo() {
    var raw = window.location.hash.replace(/^#/, "") || "/overview";
    var parts = raw.split("?");
    return {
      path: parts[0] || "/overview",
      params: new URLSearchParams(parts[1] || "")
    };
  }

  function navigate(path) {
    if (window.location.hash === "#" + path) {
      renderRoute();
    } else {
      window.location.hash = path;
    }
  }

  function setActiveNav(path) {
    var target = "overview";
    if (path.indexOf("/pay") === 0) target = "pay";
    else if (path.indexOf("/market") === 0) target = "market";
    else if (
      path.indexOf("/statement") === 0 ||
      path.indexOf("/announcements") === 0 ||
      path.indexOf("/me") === 0 ||
      path.indexOf("/lookup") === 0 ||
      path.indexOf("/qr") === 0 ||
      path.indexOf("/more") === 0
    ) target = "more";
    document.querySelectorAll(".nav-item").forEach(function (button) {
      var route = button.getAttribute("data-route");
      var active = route === "/" + target;
      button.classList.toggle("active", active);
      button.setAttribute("aria-current", active ? "page" : "false");
    });
  }

  function renderShell(title, content) {
    main.innerHTML =
      '<div class="section-head" style="margin-top:0">' +
      '<h1 class="page-title" style="margin:0">' + h(title) + "</h1>" +
      "</div>" + content;
    bindRoutes(main);
  }

  function bindRoutes(root) {
    root.querySelectorAll("[data-route]").forEach(function (element) {
      element.addEventListener("click", function (event) {
        var target = element.getAttribute("data-route");
        if (!target) return;
        event.preventDefault();
        navigate(target);
      });
    });
  }

  function empty(text) {
    return '<div class="empty">' + h(text) + "</div>";
  }

  async function overview() {
    var results = await Promise.all([
      loadMe(),
      api("/payments?limit=6"),
      api("/announcements")
    ]);
    var me = results[0];
    var paymentData = results[1];
    var announcementData = results[2];
    var balanceClass = me.balance_minor < 0 ? " negative" : "";
    var recent = paymentData.payments.length
      ? paymentData.payments
          .map(function (row) {
            var incoming = row.amount_minor > 0;
            return (
              '<div class="row">' +
              '<div class="row-main">' +
              '<div class="row-title">' + h(row.description || row.kind) + "</div>" +
              '<div class="row-sub">' + h(dateLabel(row.date)) + " · " + h(row.account_label) + "</div>" +
              "</div>" +
              '<div class="row-amount ' + (incoming ? "in" : "out") + '">' +
              h(signedMoney(row.amount_minor)) +
              "</div></div>"
            );
          })
          .join("")
      : empty("No payments yet. Your account opens at zero.");

    var latest = announcementData.announcements.slice(0, 2);
    var announcementHtml = latest.length
      ? latest
          .map(function (item) {
            return (
              '<div class="row">' +
              '<div class="row-main">' +
              '<div class="row-title">' + h(item.title) + "</div>" +
              '<div class="row-sub">' + h(dateLabel(item.published_on)) + "</div>" +
              "</div></div>"
            );
          })
          .join("")
      : empty("No announcements.");

    main.innerHTML =
      '<section class="hero-card">' +
      '<div class="hero-label">Your balance</div>' +
      '<div class="hero-balance' + balanceClass + '">' + h(money(me.balance_minor)) + "</div>" +
      '<div class="hero-row"><div class="hero-meta">' + h(me.community.unit_name) + "</div>" +
      '<div class="hero-meta">Turnover ' + h(money(me.turnover_minor)) + "</div></div>" +
      "</section>" +
      '<div class="quick-actions">' +
      '<button class="quick-action" data-route="/pay">' +
      '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>Pay</button>' +
      '<button class="quick-action" data-route="/lookup">' +
      '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="m16 16 4 4"/></svg>Lookup</button>' +
      '<button class="quick-action" data-route="/qr">' +
      '<svg viewBox="0 0 24 24"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 14h2v2h-2zM14 18h2v2h-2zM18 18h2v2h-2z"/></svg>My QR</button>' +
      "</div>" +
      '<div class="section-head"><h2>Recent activity</h2><button data-route="/statement">Statement</button></div>' +
      '<div class="list-card">' + recent + "</div>" +
      '<div class="section-head"><h2>Announcements</h2><button data-route="/announcements">All</button></div>' +
      '<div class="list-card">' + announcementHtml + "</div>";
    bindRoutes(main);
    setActiveNav("/overview");
  }

  async function payeeInfo(number, target) {
    if (!number) {
      target.innerHTML = "";
      return;
    }
    try {
      var row = await api("/members/" + encodeURIComponent(number));
      target.innerHTML =
        '<div class="lookup-result">' +
        '<div class="lookup-number">' + h(row.member_number) + "</div>" +
        '<div class="lookup-grid">' +
        '<div><div class="label">Balance</div><div class="value">' + h(money(row.balance_minor)) + "</div></div>" +
        '<div><div class="label">Turnover</div><div class="value">' + h(money(row.turnover_minor)) + "</div></div>" +
        "</div></div>";
    } catch (error) {
      target.innerHTML = '<p class="muted small">' + h(error.message) + "</p>";
    }
  }

  async function pay(params) {
    var me = await loadMe();
    var prefill = params.get("to") || "";
    renderShell(
      "Record a payment",
      '<div class="card">' +
        '<form id="pay-form" novalidate>' +
        '<div class="field"><label for="pay-to">Payee trading number</label>' +
        '<input id="pay-to" name="to" autocomplete="off" inputmode="text" placeholder="e.g. A12" value="' + h(prefill) + '" required>' +
        '<div id="payee-info"></div></div>' +
        '<div class="field"><label for="pay-amount">Amount</label>' +
        '<input id="pay-amount" name="amount" type="number" inputmode="decimal" step="0.01" min="0.01" placeholder="0.00" required>' +
        '<div class="field-hint">In ' + h(me.community.unit_name) + ". Your balance is " + h(money(me.balance_minor)) + ".</div></div>" +
        '<div class="field"><label for="pay-description">What was it for?</label>' +
        '<input id="pay-description" name="description" maxlength="200" placeholder="Bread, vegetables, a repair…"></div>' +
        '<div class="field"><label for="pay-date">Date</label>' +
        '<input id="pay-date" name="value_date" type="date" value="' + h(todayIso()) + '"></div>' +
        '<button class="btn" type="submit" id="pay-submit">Confirm payment</button>' +
        "</form></div>" +
        '<p class="small muted">The payee does not have to acknowledge this payment. A transaction fee, if the community charges one, is included above.</p>'
    );
    var form = document.getElementById("pay-form");
    var toInput = document.getElementById("pay-to");
    var info = document.getElementById("payee-info");
    toInput.addEventListener("change", function () { payeeInfo(toInput.value.trim(), info); });
    if (prefill) await payeeInfo(prefill, info);

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      var button = document.getElementById("pay-submit");
      var to = toInput.value.trim();
      var amount = document.getElementById("pay-amount").value.trim();
      var description = document.getElementById("pay-description").value.trim();
      var valueDate = document.getElementById("pay-date").value;
      if (!to || !amount) {
        showToast("Enter a payee and an amount.", true);
        return;
      }
      button.disabled = true;
      button.textContent = "Recording…";
      try {
        await api("/payments/", {
          method: "POST",
          body: JSON.stringify({
            to: to,
            amount: amount,
            description: description,
            value_date: valueDate,
            idempotency_key: (window.crypto && window.crypto.randomUUID)
              ? window.crypto.randomUUID()
              : String(Date.now()) + Math.random().toString(16).slice(2)
          })
        });
        await loadMe();
        main.innerHTML =
          '<div class="card center">' +
          '<h2 class="page-title">Payment recorded</h2>' +
          '<p class="muted">Your new balance is ' + h(money(state.me.balance_minor)) + " " + h(state.me.community.unit_name) + ".</p>" +
          '<p style="margin-top:1rem"><button class="btn" data-route="/overview">Back to overview</button></p>' +
          "</div>";
        bindRoutes(main);
      } catch (error) {
        showToast(error.message, true);
        button.disabled = false;
        button.textContent = "Confirm payment";
      }
    });
  }

  async function statement(params) {
    var periodData = await api("/periods");
    var periods = periodData.periods || [];
    var selected = params.get("period") || (periods.length ? periods[0].id : "all");
    renderShell(
      "Statement",
      '<div class="field"><label for="statement-period">Period</label>' +
        '<select id="statement-period"><option value="all"' + (selected === "all" ? " selected" : "") + ">All transactions</option>" +
        periods
          .map(function (period) {
            return '<option value="' + h(period.id) + '"' + (period.id === selected ? " selected" : "") + ">" +
              h(period.label) + " (" + h(dateLabel(period.opens_on)) + " – " + h(dateLabel(period.closes_on)) + ")</option>";
          })
          .join("") +
        "</select></div>" +
        '<div id="statement-body"><div class="loading-state"><span class="spinner"></span><p>Loading…</p></div></div>'
    );
    var select = document.getElementById("statement-period");
    select.addEventListener("change", function () {
      window.location.hash = "/statement?period=" + encodeURIComponent(select.value);
    });
    await renderStatement(selected);
  }

  async function renderStatement(selected) {
    var data = await api("/statement?period=" + encodeURIComponent(selected));
    var rows = data.rows.length
      ? data.rows
          .map(function (row, index) {
            return (
              "<tr>" +
              "<td>" + h(index + 1) + "</td>" +
              "<td>" + h(dateLabel(row.date)) + "</td>" +
              "<td>" + h(row.account_label) + "</td>" +
              "<td>" + h(row.description) + "</td>" +
              '<td class="num">' + (row.amount_minor > 0 ? h(money(row.amount_minor)) : "") + "</td>" +
              '<td class="num">' + (row.amount_minor < 0 ? h(money(row.amount_minor)) : "") + "</td>" +
              '<td class="num">' + h(money(row.balance_minor)) + "</td>" +
              "</tr>"
            );
          })
          .join("")
      : '<tr><td colspan="7" class="center muted">No transactions in this period.</td></tr>';
    document.getElementById("statement-body").innerHTML =
      '<div class="card" style="padding:0.5rem;overflow-x:auto">' +
      '<table class="statement-table"><thead><tr>' +
      "<th>#</th><th>Date</th><th>Account</th><th>Description</th>" +
      '<th class="num">Credit</th><th class="num">Debit</th><th class="num">Balance</th>' +
      "</tr></thead><tbody>" +
      '<tr><td colspan="6"><strong>Brought forward</strong></td><td class="num">' + h(money(data.opening_minor)) + "</td></tr>" +
      rows +
      '<tr class="total"><td colspan="4">Totals for the period</td><td class="num">' + h(money(data.period_credit_minor)) + '</td><td class="num">' + h(money(data.period_debit_minor)) + '</td><td></td></tr>' +
      '<tr class="total"><td colspan="6">Carried forward</td><td class="num">' + h(money(data.closing_minor)) + "</td></tr>" +
      "</tbody></table></div>" +
      '<p class="statement-note">' + h(data.correction_notice) + "</p>";
  }

  function listingCard(item) {
    var archive = item.mine && item.status === "active"
      ? '<div class="listing-actions">' +
        '<button class="btn small secondary" data-edit="' + h(item.id) + '">Edit</button>' +
        '<button class="btn small danger" data-archive="' + h(item.id) + '">Archive</button></div>'
      : "";
    return (
      '<article class="listing-card">' +
      '<div class="listing-head"><div class="listing-title">' + h(item.title) + "</div>" +
      '<span class="badge ' + h(item.kind) + '">' + h(item.kind) + "</span></div>" +
      (item.body ? '<div class="listing-body">' + h(item.body) + "</div>" : "") +
      '<div class="listing-meta"><span>' + h(item.author_number) + "</span>" +
      (item.category ? "<span>· " + h(item.category) + "</span>" : "") +
      (item.expires_on ? "<span>· expires " + h(dateLabel(item.expires_on)) + "</span>" : "") +
      (item.mine ? '<span class="badge mine">mine</span>' : "") +
      (item.status && item.status !== "active" ? '<span class="badge request">' + h(item.status) + "</span>" : "") +
      "</div>" + archive + "</article>"
    );
  }

  function bindListingActions() {
    main.querySelectorAll("[data-edit]").forEach(function (button) {
      button.addEventListener("click", function () {
        navigate("/market/" + button.getAttribute("data-edit") + "/edit");
      });
    });
    main.querySelectorAll("[data-archive]").forEach(function (button) {
      button.addEventListener("click", async function () {
        if (!window.confirm("Archive this listing?")) return;
        try {
          await api("/listings/" + button.getAttribute("data-archive"), { method: "DELETE" });
          showToast("Listing archived.");
          renderRoute();
        } catch (error) {
          showToast(error.message, true);
        }
      });
    });
  }

  async function market(params) {
    var kind = params.get("kind") || "";
    var mine = params.get("mine") === "1";
    var query = mine ? "?mine=1" : (kind ? "?kind=" + encodeURIComponent(kind) : "");
    var data = await api("/listings" + query);
    var listings = data.listings || [];
    var tabs =
      '<div class="tabs">' +
      '<button class="tab' + (!kind && !mine ? " active" : "") + '" data-market="">All</button>' +
      '<button class="tab' + (kind === "offer" ? " active" : "") + '" data-market="offer">Offers</button>' +
      '<button class="tab' + (kind === "request" ? " active" : "") + '" data-market="request">Requests</button>' +
      '<button class="tab' + (mine ? " active" : "") + '" data-market-mine="1">Mine</button>' +
      "</div>";
    var cards = listings.length
      ? listings.map(listingCard).join("")
      : empty("No listings here yet.");
    renderShell(
      "Marketplace",
      '<button class="btn" data-route="/market/new">Post an offer or request</button>' +
        '<div style="height:0.9rem"></div>' + tabs + cards
    );
    main.querySelectorAll("[data-market]").forEach(function (button) {
      button.addEventListener("click", function () {
        var value = button.getAttribute("data-market");
        navigate("/market" + (value ? "?kind=" + value : ""));
      });
    });
    var mineTab = main.querySelector("[data-market-mine]");
    if (mineTab) mineTab.addEventListener("click", function () { navigate("/market?mine=1"); });
    bindListingActions();
  }

  async function listingForm(id) {
    var categories = (await api("/categories")).categories || [];
    var listing = null;
    if (id) {
      var mine = (await api("/listings?mine=1")).listings || [];
      listing = mine.find(function (item) { return item.id === id; });
      if (!listing) throw new Error("That listing was not found.");
    }
    var title = listing ? "Edit listing" : "Post to the marketplace";
    var categoryOptions = '<option value="">No category</option>' + categories
      .map(function (category) {
        var selected = listing && listing.category === category.name ? " selected" : "";
        return '<option value="' + h(category.id) + '"' + selected + ">" + h(category.name) + "</option>";
      })
      .join("");
    renderShell(
      title,
      '<div class="card"><form id="listing-form">' +
        '<div class="field"><label for="listing-kind">Type</label><select id="listing-kind">' +
        '<option value="offer"' + (listing && listing.kind === "offer" ? " selected" : "") + ">Offer</option>" +
        '<option value="request"' + (listing && listing.kind === "request" ? " selected" : "") + ">Request</option>" +
        "</select></div>" +
        '<div class="field"><label for="listing-title">Title</label><input id="listing-title" maxlength="200" required value="' + h(listing ? listing.title : "") + '"></div>' +
        '<div class="field"><label for="listing-body">Details</label><textarea id="listing-body" placeholder="What are you offering or asking for?">' + h(listing ? listing.body : "") + "</textarea></div>" +
        '<div class="field"><label for="listing-category">Category</label><select id="listing-category">' + categoryOptions + "</select></div>" +
        '<div class="field"><label for="listing-expires">Expires on</label><input id="listing-expires" type="date" value="' + h(listing && listing.expires_on ? listing.expires_on : "") + '"></div>' +
        '<button class="btn" type="submit" id="listing-submit">' + (listing ? "Save listing" : "Post listing") + "</button>" +
        "</form></div>"
    );
    var form = document.getElementById("listing-form");
    var key = (window.crypto && window.crypto.randomUUID)
      ? window.crypto.randomUUID()
      : String(Date.now());
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      var payload = {
        kind: document.getElementById("listing-kind").value,
        title: document.getElementById("listing-title").value.trim(),
        body: document.getElementById("listing-body").value.trim(),
        category_id: document.getElementById("listing-category").value,
        expires_on: document.getElementById("listing-expires").value,
        idempotency_key: key
      };
      if (!payload.title) {
        showToast("Give the listing a title.", true);
        return;
      }
      var button = document.getElementById("listing-submit");
      button.disabled = true;
      try {
        await api("/listings" + (listing ? "/" + listing.id : "/"), {
          method: listing ? "PATCH" : "POST",
          body: JSON.stringify(payload)
        });
        showToast(listing ? "Listing saved." : "Listing posted.");
        navigate("/market?mine=1");
      } catch (error) {
        showToast(error.message, true);
        button.disabled = false;
      }
    });
  }

  async function announcements() {
    var data = await api("/announcements");
    var items = data.announcements || [];
    renderShell(
      "Announcements",
      items.length
        ? items.map(function (item) {
            return '<article class="listing-card">' +
              '<div class="listing-title">' + h(item.title) + "</div>" +
              '<div class="listing-meta"><span>' + h(dateLabel(item.published_on)) + "</span>" +
              (item.author ? "<span>· " + h(item.author) + "</span>" : "") + "</div>" +
              (item.body ? '<div class="listing-body">' + h(item.body) + "</div>" : "") +
              "</article>";
          }).join("")
        : empty("No announcements.")
    );
  }

  async function profile() {
    var me = await loadMe();
    var member = me.member;
    renderShell(
      "My details",
      '<div class="card">' +
        '<div class="row"><div class="row-main"><div class="row-title">Trading number</div><div class="row-sub">' + h(me.membership.member_number) + "</div></div></div>" +
        '<div class="row"><div class="row-main"><div class="row-title">Role</div><div class="row-sub">' + h(me.membership.role) + "</div></div></div>" +
        '<div class="row"><div class="row-main"><div class="row-title">Membership expires</div><div class="row-sub">' + h(me.membership.expires_on ? dateLabel(me.membership.expires_on) : "—") + "</div></div></div>" +
        "</div>" +
        '<div class="card"><form id="profile-form">' +
        '<div class="field"><label for="first-name">First name</label><input id="first-name" value="' + h(member.first_name) + '" required></div>' +
        '<div class="field"><label for="last-name">Last name</label><input id="last-name" value="' + h(member.last_name) + '" required></div>' +
        '<div class="field"><label for="email">Email</label><input id="email" type="email" value="' + h(member.email || "") + '"></div>' +
        '<div class="field"><label for="phone">Phone</label><input id="phone" value="' + h(member.phone || "") + '"></div>' +
        '<div class="field"><label for="alt-phone">Alternative phone</label><input id="alt-phone" value="' + h(member.alt_phone || "") + '"></div>' +
        '<div class="field"><label for="address1">Address line 1</label><input id="address1" value="' + h(member.address_line1 || "") + '"></div>' +
        '<div class="field"><label for="address2">Address line 2</label><input id="address2" value="' + h(member.address_line2 || "") + '"></div>' +
        '<div class="field"><label for="town">Town</label><input id="town" value="' + h(member.town || "") + '"></div>' +
        '<div class="field"><label for="postcode">Postcode</label><input id="postcode" value="' + h(member.postcode || "") + '"></div>' +
        '<div class="field"><label for="region">Region</label><input id="region" value="' + h(member.region || "") + '"></div>' +
        '<button class="btn" type="submit" id="profile-submit">Save my details</button>' +
        "</form></div>"
    );
    var form = document.getElementById("profile-form");
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      var button = document.getElementById("profile-submit");
      button.disabled = true;
      try {
        await api("/me", {
          method: "PATCH",
          body: JSON.stringify({
            first_name: document.getElementById("first-name").value,
            last_name: document.getElementById("last-name").value,
            email: document.getElementById("email").value,
            phone: document.getElementById("phone").value,
            alt_phone: document.getElementById("alt-phone").value,
            address_line1: document.getElementById("address1").value,
            address_line2: document.getElementById("address2").value,
            town: document.getElementById("town").value,
            postcode: document.getElementById("postcode").value,
            region: document.getElementById("region").value
          })
        });
        showToast("Your details have been saved.");
      } catch (error) {
        showToast(error.message, true);
      } finally {
        button.disabled = false;
      }
    });
  }

  async function lookup(params) {
    var prefill = params.get("number") || "";
    renderShell(
      "Member Lookup",
      '<div class="card"><form id="lookup-form">' +
        '<div class="field"><label for="lookup-number">Trading number</label>' +
        '<input id="lookup-number" inputmode="text" placeholder="e.g. A12" value="' + h(prefill) + '" required>' +
        '<div class="field-hint">You will see the trading number, balance and turnover only.</div></div>' +
        '<button class="btn" type="submit">Look up</button></form></div>' +
        '<div id="lookup-result"></div>'
    );
    var input = document.getElementById("lookup-number");
    var result = document.getElementById("lookup-result");
    async function run() {
      var number = input.value.trim();
      if (!number) return;
      try {
        var row = await api("/members/" + encodeURIComponent(number));
        result.innerHTML =
          '<div class="lookup-result">' +
          '<div class="lookup-number">' + h(row.member_number) + "</div>" +
          '<div class="lookup-grid">' +
          '<div><div class="label">Balance</div><div class="value">' + h(money(row.balance_minor)) + "</div></div>" +
          '<div><div class="label">Turnover</div><div class="value">' + h(money(row.turnover_minor)) + "</div></div>" +
          "</div>" +
          '<p style="margin-top:1rem"><button class="btn" id="lookup-pay">Pay this member</button></p></div>';
        var payButton = document.getElementById("lookup-pay");
        payButton.addEventListener("click", function () {
          navigate("/pay?to=" + encodeURIComponent(row.member_number));
        });
      } catch (error) {
        result.innerHTML = '<p class="muted small">' + h(error.message) + "</p>";
      }
    }
    document.getElementById("lookup-form").addEventListener("submit", function (event) {
      event.preventDefault();
      run();
    });
    if (prefill) run();
  }

  async function qr() {
    var data = await api("/qr");
    renderShell(
      "My QR code",
      '<div class="card qr-card">' +
        '<p class="muted small">Show this to the payer. It carries your community and trading number, never an amount.</p>' +
        data.svg +
        '<div class="lookup-number">' + h(data.member_number) + "</div>" +
        '<p class="qr-url">' + h(data.url) + "</p>" +
        "</div>" +
        '<p class="small muted">A payer scans it, enters the amount and description, and confirms. Manual Member Lookup still works.</p>'
    );
  }

  function more() {
    var install = state.installPrompt
      ? '<button id="install-app" class="btn secondary" style="margin-bottom:0.8rem">Install this app</button>'
      : "";
    renderShell(
      "More",
      install +
        '<div class="card actions-list">' +
        '<a href="#/statement">Statement <span class="chev">›</span></a>' +
        '<a href="#/announcements">Announcements <span class="chev">›</span></a>' +
        '<a href="#/lookup">Member Lookup <span class="chev">›</span></a>' +
        '<a href="#/qr">My QR code <span class="chev">›</span></a>' +
        '<a href="#/me">My details <span class="chev">›</span></a>' +
        "</div>" +
        '<div class="card" style="padding:0">' +
        '<button type="button" id="sign-out" class="row" style="width:100%;border:0;background:none;text-align:left;padding:0.95rem">' +
        '<span>Sign out</span><span class="chev">›</span></button></div>' +
        '<p class="small muted center">' + h(body.dataset.communitySlug) + " member app</p>"
    );
    var signOut = document.getElementById("sign-out");
    if (signOut) {
      signOut.addEventListener("click", async function () {
        signOut.disabled = true;
        try {
          var response = await fetch("/logout/", {
            method: "POST",
            headers: { "X-CSRFToken": CSRF },
            credentials: "same-origin"
          });
          if (response.status === 503) {
            showToast("The backup stopped the sign-out. Please try again.", true);
            signOut.disabled = false;
            return;
          }
          window.location.href = "/login/";
        } catch (error) {
          showToast("The sign-out did not complete.", true);
          signOut.disabled = false;
        }
      });
    }
    var installButton = document.getElementById("install-app");
    if (installButton) {
      installButton.addEventListener("click", async function () {
        if (!state.installPrompt) return;
        state.installPrompt.prompt();
        await state.installPrompt.userChoice;
        state.installPrompt = null;
        renderRoute();
      });
    }
  }

  async function renderRoute() {
    var info = routeInfo();
    setActiveNav(info.path);
    try {
      if (info.path === "/" || info.path === "/overview") await overview();
      else if (info.path === "/pay") await pay(info.params);
      else if (info.path === "/statement") await statement(info.params);
      else if (info.path === "/market") await market(info.params);
      else if (info.path === "/market/new") await listingForm(null);
      else if (/^\/market\/[^/]+\/edit$/.test(info.path)) {
        await listingForm(info.path.split("/")[2]);
      } else if (info.path === "/announcements") await announcements();
      else if (info.path === "/me") await profile();
      else if (info.path === "/lookup") await lookup(info.params);
      else if (info.path === "/qr") await qr();
      else if (info.path === "/more") more();
      else {
        renderShell("Not found", empty("That page does not exist."));
      }
      window.scrollTo(0, 0);
    } catch (error) {
      showError(error);
    }
  }

  function updateOnline() {
    var banner = document.getElementById("offline-banner");
    if (!banner) return;
    banner.hidden = navigator.onLine;
  }

  document.querySelectorAll(".nav-item").forEach(function (button) {
    button.addEventListener("click", function () {
      navigate(button.getAttribute("data-route"));
    });
  });
  document.getElementById("open-more").addEventListener("click", function () {
    navigate("/more");
  });
  window.addEventListener("hashchange", renderRoute);
  window.addEventListener("online", updateOnline);
  window.addEventListener("offline", updateOnline);
  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    state.installPrompt = event;
  });

  updateOnline();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(SW_URL).catch(function () {
      /* Installation is optional; the app still works without it. */
    });
  }
  renderRoute();
})();
