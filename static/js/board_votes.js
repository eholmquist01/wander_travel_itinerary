// Live board votes: send votes without reloading the page,
// and pick up other members' votes every few seconds.
(function () {
  var grid = document.querySelector(".place-grid");
  if (!grid) return;                                   // board has no places yet

  var showingVotes = grid.dataset.showVotes === "yes";
  var membersNow = Number(grid.dataset.members);
  var votesUrl = "/boards/" + grid.dataset.boardId + "/votes";
  var headers = { "X-Requested-With": "fetch" };

  function placeIds() {
    return Array.prototype.map.call(grid.children, function (li) {
      return li.id.replace("place-", "");
    });
  }

  function apply(data) {
    if (!data || !data.places) return;
    var newIds = data.places.map(function (p) { return p.id; });

    // Someone joined/left, or added/removed a place: reload to show it
    if (data.show_votes !== showingVotes || data.members !== membersNow ||
        newIds.slice().sort().join() !== placeIds().sort().join()) {
      location.reload();
      return;
    }
    if (!showingVotes) return;

    data.places.forEach(function (p) {
      var li = document.getElementById("place-" + p.id);
      if (!li) return;
      var up = li.querySelector(".vote-up");
      var down = li.querySelector(".vote-down");
      up.querySelector(".vote-num").textContent = p.ups;
      down.querySelector(".vote-num").textContent = p.downs;
      up.classList.toggle("voted", p.my_vote === 1);
      down.classList.toggle("voted", p.my_vote === -1);
      up.setAttribute("aria-pressed", p.my_vote === 1);
      down.setAttribute("aria-pressed", p.my_vote === -1);
      li.querySelector(".everyone-badge").hidden = !p.everyone_in;
    });

    // Keep the board sorted by votes
    if (newIds.join() !== placeIds().join()) {
      newIds.forEach(function (id) {
        grid.appendChild(document.getElementById("place-" + id));
      });
    }
  }

  // Vote without reloading the page
  document.querySelectorAll(".vote-form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector("button");
      button.disabled = true;
      fetch(form.action, { method: "POST", body: new FormData(form), headers: headers, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(apply)
        .catch(function () {})
        .then(function () { button.disabled = false; });
    });
  });

  // Check for other members' votes every 3 seconds (skipped while the tab is hidden)
  setInterval(function () {
    if (document.hidden) return;
    fetch(votesUrl, { headers: headers, credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(apply)
      .catch(function () {});
  }, 3000);
})();