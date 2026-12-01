// Onboarding and trip vibe pages.

(function () {
  // Live "x chosen" counter that blocks choosing more than the max
  function limitChoices(form, selector, max, counter) {
    var inputs = Array.prototype.slice.call(form.querySelectorAll(selector));
    if (!inputs.length || !counter) return;

    function update() {
      var chosen = inputs.filter(function (i) { return i.checked; }).length;
      counter.textContent = chosen;
      inputs.forEach(function (i) {
        var full = chosen >= max && !i.checked;
        i.disabled = full;
        i.closest("label").classList.toggle("is-disabled", full);
      });
    }

    // Listen to every input in the form so switching away from a choice also updates the count
    form.addEventListener("change", update);
    update();
  }

  var form = document.getElementById("onboarding");
  if (form) {
    limitChoices(form, 'input[name^="interest_"][value="like"]',
                 parseInt(form.dataset.maxLikes, 10) || 4,
                 form.querySelector("[data-like-count]"));
  }

  // ---------- First-time onboarding: one question per screen ----------
  // The preferences page (data-mode="all") shows everything at once, so it skips this.
  if (form && form.dataset.mode === "steps") {
    var steps = Array.prototype.slice.call(form.querySelectorAll(".ob-step"));
    var back = form.querySelector("[data-back]");
    var next = form.querySelector("[data-next]");
    var finish = form.querySelector("[data-finish]");
    var progress = form.querySelector(".ob-progress");
    var bar = form.querySelector(".ob-progress-bar");
    var label = form.querySelector("[data-progress-label]");
    var count = form.querySelector("[data-progress-count]");
    var current = 0;

    // After a validation error, the server tells us which step to reopen
    if (form.dataset.start) {
      var start = steps.findIndex(function (s) { return s.id === form.dataset.start; });
      if (start >= 0) current = start;
    }

    form.classList.add("is-stepper");
    progress.hidden = false;

    function show(index, scroll) {
      current = Math.max(0, Math.min(index, steps.length - 1));
      var last = current === steps.length - 1;

      steps.forEach(function (s, k) { s.classList.toggle("is-active", k === current); });
      back.hidden = current === 0;
      next.hidden = last;      // Next and Finish share the same spot:
      finish.hidden = !last;   // Finish only appears on the last screen

      bar.style.width = ((current + 1) / steps.length * 100) + "%";
      label.textContent = steps[current].dataset.label;
      count.textContent = (current + 1) + " of " + steps.length;

      if (scroll) {
        window.scrollTo({ top: form.getBoundingClientRect().top + window.scrollY - 16, behavior: "smooth" });
      }
    }

    back.addEventListener("click", function () { show(current - 1, true); });
    next.addEventListener("click", function () { show(current + 1, true); });

    // Pressing Enter before the last screen moves forward instead of submitting early
    form.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && e.target.tagName !== "TEXTAREA" && current < steps.length - 1) {
        e.preventDefault();
        show(current + 1, true);
      }
    });

    // Picking an answer on a this-or-that question moves to the next one
    form.querySelectorAll(".ob-pair-step input[type=radio]").forEach(function (input) {
      input.addEventListener("change", function () {
        setTimeout(function () { show(current + 1, false); }, 280);
      });
    });

    show(current, false);
  }

  // ---------- Trip vibe: focus limit ----------
  var vibeForm = document.getElementById("trip-vibe");
  if (vibeForm) {
    limitChoices(vibeForm, 'input[name="focus"]',
                 parseInt(vibeForm.dataset.maxFocus, 10) || 3,
                 vibeForm.querySelector("[data-focus-count]"));
  }
})();