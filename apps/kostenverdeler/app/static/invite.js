(function () {
  var form = document.getElementById("invite-form");
  if (!form) return;

  var input = document.getElementById("invite-input");
  var list = document.getElementById("invite-suggestions");
  var button = document.getElementById("invite-button");
  var status = document.getElementById("invite-status");
  var names = JSON.parse(form.dataset.names);
  var active = -1;

  // Exacte naam (hoofdletterongevoelig) -> de juiste schrijfwijze, anders null
  function canonical(value) {
    var v = value.trim().toLowerCase();
    for (var i = 0; i < names.length; i++) {
      if (names[i].toLowerCase() === v) return names[i];
    }
    return null;
  }

  // Namen waar de getypte letters ergens in voorkomen; beginnende treffers eerst
  function matches(value) {
    var v = value.trim().toLowerCase();
    var starts = [];
    var inside = [];
    names.forEach(function (n) {
      var pos = n.toLowerCase().indexOf(v);
      if (pos === 0) starts.push(n);
      else if (pos > 0) inside.push(n);
    });
    return starts.concat(inside).slice(0, 6);
  }

  // Toon de naam met de getypte letters vet
  function fillName(li, name, query) {
    var pos = query ? name.toLowerCase().indexOf(query) : -1;
    if (pos < 0) {
      li.textContent = name;
      return;
    }
    li.appendChild(document.createTextNode(name.slice(0, pos)));
    var strong = document.createElement("strong");
    strong.textContent = name.slice(pos, pos + query.length);
    li.appendChild(strong);
    li.appendChild(document.createTextNode(name.slice(pos + query.length)));
  }

  function updateStatus() {
    var hit = canonical(input.value);
    button.disabled = !hit;
    if (!input.value.trim()) {
      status.textContent = "";
      status.className = "invite-status";
    } else if (hit) {
      status.textContent = "\u2713 " + hit + " gevonden";
      status.className = "invite-status ok";
    } else {
      status.textContent = "Geen gebruiker met deze naam";
      status.className = "invite-status bad";
    }
  }

  function highlight() {
    for (var i = 0; i < list.children.length; i++) {
      var on = i === active;
      list.children[i].classList.toggle("active", on);
      list.children[i].setAttribute("aria-selected", on ? "true" : "false");
    }
  }

  function choose(name) {
    input.value = name;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    updateStatus();
    input.focus();
  }

  function render() {
    var query = input.value.trim().toLowerCase();
    var found = matches(input.value);
    list.innerHTML = "";
    active = -1;
    found.forEach(function (name) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      fillName(li, name, query);
      // mousedown i.p.v. click, zodat de blur van het veld niet eerst het lijstje sluit
      li.addEventListener("mousedown", function (e) {
        e.preventDefault();
        choose(name);
      });
      list.appendChild(li);
    });
    list.hidden = found.length === 0;
    input.setAttribute("aria-expanded", String(!list.hidden));
    updateStatus();
  }

  input.addEventListener("input", render);
  input.addEventListener("focus", render);
  input.addEventListener("blur", function () {
    list.hidden = true;
  });
  input.addEventListener("keydown", function (e) {
    var items = list.children;
    if (e.key === "ArrowDown" && items.length) {
      e.preventDefault();
      active = (active + 1) % items.length;
      highlight();
    } else if (e.key === "ArrowUp" && items.length) {
      e.preventDefault();
      active = (active - 1 + items.length) % items.length;
      highlight();
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      choose(items[active].textContent);
    } else if (e.key === "Escape") {
      list.hidden = true;
    }
  });

  form.addEventListener("submit", function (e) {
    var hit = canonical(input.value);
    if (!hit) {
      e.preventDefault();
      updateStatus();
      return;
    }
    input.value = hit;
  });

  updateStatus();
})();
