/* Passkeys in the browser.
 *
 * The server sends the WebAuthn options as JSON with base64url fields; these
 * helpers turn them into the ArrayBuffers the browser API expects, and turn
 * the resulting credential back into JSON the server can verify.
 */
(function () {
  "use strict";

  function communityPrefix() {
    return document.body.getAttribute("data-community-prefix") || "";
  }

  function csrfToken() {
    var input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function b64urlToBytes(value) {
    if (typeof value !== "string") return value;
    var padded = value.replace(/-/g, "+").replace(/_/g, "/");
    while (padded.length % 4) padded += "=";
    var raw = atob(padded);
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
    return bytes;
  }

  function bytesToB64url(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = "";
    for (var i = 0; i < bytes.length; i += 1) {
      binary += String.fromCharCode(bytes[i]);
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  async function postJSON(url, body) {
    var response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken()
      },
      body: JSON.stringify(body || {})
    });
    var data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) {
      throw new Error(data.error || "The request did not succeed.");
    }
    return data;
  }

  function prepareCreation(options) {
    options.challenge = b64urlToBytes(options.challenge);
    options.user.id = b64urlToBytes(options.user.id);
    if (options.excludeCredentials) {
      options.excludeCredentials.forEach(function (item) {
        item.id = b64urlToBytes(item.id);
      });
    }
    return options;
  }

  function prepareRequest(options) {
    options.challenge = b64urlToBytes(options.challenge);
    if (options.allowCredentials && options.allowCredentials.length) {
      options.allowCredentials.forEach(function (item) {
        item.id = b64urlToBytes(item.id);
      });
    } else {
      delete options.allowCredentials;
    }
    return options;
  }

  function registrationToJSON(credential) {
    return {
      id: credential.id,
      rawId: bytesToB64url(credential.rawId),
      type: credential.type,
      clientExtensionResults: credential.getClientExtensionResults
        ? credential.getClientExtensionResults()
        : {},
      response: {
        clientDataJSON: bytesToB64url(credential.response.clientDataJSON),
        attestationObject: bytesToB64url(credential.response.attestationObject),
        transports: credential.response.getTransports
          ? credential.response.getTransports()
          : []
      }
    };
  }

  function assertionToJSON(credential) {
    return {
      id: credential.id,
      rawId: bytesToB64url(credential.rawId),
      type: credential.type,
      clientExtensionResults: credential.getClientExtensionResults
        ? credential.getClientExtensionResults()
        : {},
      response: {
        clientDataJSON: bytesToB64url(credential.response.clientDataJSON),
        authenticatorData: bytesToB64url(credential.response.authenticatorData),
        signature: bytesToB64url(credential.response.signature),
        userHandle: credential.response.userHandle
          ? bytesToB64url(credential.response.userHandle)
          : null
      }
    };
  }

  function showError(message) {
    var box = document.getElementById("passkey-error");
    if (!box) { window.alert(message); return; }
    box.textContent = message;
    box.hidden = false;
  }

  async function addPasskey() {
    var nameInput = document.getElementById("passkey-name");
    try {
      var options = await postJSON(communityPrefix() + "/settings/passkeys/options/", {});
      var credential = await navigator.credentials.create({
        publicKey: prepareCreation(options)
      });
      await postJSON(communityPrefix() + "/settings/passkeys/register/", {
        credential: registrationToJSON(credential),
        name: nameInput ? nameInput.value : "Passkey"
      });
      window.location.reload();
    } catch (error) {
      showError(error.message || "The passkey could not be added.");
    }
  }

  async function signInWithPasskey() {
    var usernameInput = document.getElementById("username");
    try {
      var options = await postJSON(communityPrefix() + "/login/passkey/options/", {
        username: usernameInput ? usernameInput.value : ""
      });
      var credential = await navigator.credentials.get({
        publicKey: prepareRequest(options)
      });
      var result = await postJSON(communityPrefix() + "/login/passkey/verify/", {
        credential: assertionToJSON(credential)
      });
      window.location = result.redirect || "/";
    } catch (error) {
      showError(error.message || "That passkey could not sign you in.");
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    var add = document.getElementById("passkey-add");
    if (add) add.addEventListener("click", addPasskey);
    var signIn = document.getElementById("passkey-signin");
    if (signIn) signIn.addEventListener("click", signInWithPasskey);
  });
})();
