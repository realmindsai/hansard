// Keyboard shortcuts (hansard-rff).
//
// The masthead has advertised "Ctrl K" / "⌘K" since the redesign, with a
// platform-aware label swap that made it look implemented. It never was — there
// was no key handler anywhere in the codebase. This is that handler.
//
// The masthead control is an <a href="/search"> pill, not an input, so on most
// pages there is nothing to focus and the shortcut has to navigate. On /search
// itself there is a real field, and focusing it (selecting any existing text, so
// a second search replaces rather than appends) is the useful behaviour.

(function () {
  'use strict';

  var SEARCH_PATH = '/search';

  function isTypingTarget(el) {
    if (!el) return false;
    if (el.isContentEditable) return true;
    var tag = el.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
  }

  function searchField() {
    return document.querySelector('input[name="q"]');
  }

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'k' && event.key !== 'K') return;
    if (!(event.metaKey || event.ctrlKey)) return;
    if (event.altKey) return;

    var field = searchField();

    // Let the keystroke through when the reader is typing somewhere else — a
    // global handler that fires mid-sentence is a worse bug than a missing
    // shortcut. The search field itself is exempt: re-pressing the shortcut
    // there should reselect, which is what people expect from this binding.
    if (isTypingTarget(document.activeElement) && document.activeElement !== field) {
      return;
    }

    // Only claim the key once we know we can honour it, so the browser's own
    // Ctrl-K still works if this page has no search affordance at all.
    event.preventDefault();

    if (field) {
      field.focus();
      if (typeof field.select === 'function') field.select();
      return;
    }
    window.location.href = SEARCH_PATH;
  });
})();
